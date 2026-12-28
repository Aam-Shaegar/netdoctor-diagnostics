use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::{Arc, mpsc};
use std::time::Duration;
use tauri::{Manager, WebviewWindow, WindowEvent};
use webview2_com::Microsoft::Web::WebView2::Win32::ICoreWebView2_3;
use webview2_com::TrySuspendCompletedHandler;
use windows_core::Interface;

#[derive(Default)]
pub struct Renderer {
    started: AtomicBool,
    hidden: AtomicBool,
    suspended: AtomicU32,
    restored: AtomicU32,
}

impl Renderer {
    pub fn hidden(&self) -> bool {
        self.hidden.load(Ordering::Acquire)
    }

    pub fn counts(&self) -> (u32, u32) {
        (
            self.suspended.load(Ordering::Acquire),
            self.restored.load(Ordering::Acquire),
        )
    }

    fn sync(self: &Arc<Self>, window: &WebviewWindow) -> tauri::Result<()> {
        let hidden = !window.is_visible()? || window.is_minimized()?;
        let state = self.clone();
        window.with_webview(move |webview| {
            if state.hidden.load(Ordering::Acquire) == hidden {
                return;
            }
            let controller = webview.controller();
            if unsafe { controller.SetIsVisible(!hidden) }.is_err() {
                return;
            }
            state.hidden.store(hidden, Ordering::Release);
            if !hidden {
                state.restored.fetch_add(1, Ordering::AcqRel);
                return;
            }
            let Ok(page) = unsafe { controller.CoreWebView2() }
                .and_then(|core| core.cast::<ICoreWebView2_3>())
            else {
                return;
            };
            let complete =
                TrySuspendCompletedHandler::create(Box::new(move |result, did_suspend| {
                    if result.is_ok() && did_suspend {
                        state.suspended.fetch_add(1, Ordering::AcqRel);
                    }
                    Ok(())
                }));
            let _ = unsafe { page.TrySuspend(&complete) };
        })
    }
}

pub fn listen(window: &WebviewWindow) {
    let state = window.state::<Arc<Renderer>>().inner().clone();
    if state.started.swap(true, Ordering::AcqRel) {
        return;
    }
    let handle = window.app_handle().clone();
    let label = window.label().to_owned();
    let (wake, events) = mpsc::sync_channel(1);
    window.on_window_event(move |event| {
        if matches!(
            event,
            WindowEvent::Focused(_) | WindowEvent::Resized(_) | WindowEvent::Destroyed
        ) {
            let _ = wake.try_send(());
        }
    });
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_secs(8));
        loop {
            let Some(view) = handle.get_webview_window(&label) else {
                break;
            };
            let _ = state.sync(&view);
            drop(view);
            if events.recv().is_err() {
                break;
            }
        }
    });
}
