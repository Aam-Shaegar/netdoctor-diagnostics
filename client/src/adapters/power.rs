#[cfg(target_os = "macos")]
fn milliseconds(id: libc::clockid_t) -> Option<u64> {
    let mut stamp = std::mem::MaybeUninit::uninit();
    if unsafe { libc::clock_gettime(id, stamp.as_mut_ptr()) } != 0 {
        return None;
    }
    let stamp = unsafe { stamp.assume_init() };
    let seconds = u64::try_from(stamp.tv_sec).ok()?;
    let nanos = u64::try_from(stamp.tv_nsec).ok()?;
    seconds.checked_mul(1000)?.checked_add(nanos / 1_000_000)
}

#[cfg(target_os = "macos")]
fn counters() -> Option<(u64, u64, u64)> {
    Some((
        milliseconds(libc::CLOCK_UPTIME_RAW)?,
        milliseconds(libc::CLOCK_MONOTONIC_RAW)?,
        milliseconds(libc::CLOCK_UPTIME_RAW)?,
    ))
}

#[cfg(windows)]
fn counters() -> Option<(u64, u64, u64)> {
    use windows_sys::Win32::System::WindowsProgramming::{
        QueryInterruptTime, QueryUnbiasedInterruptTime,
    };
    let (mut before, mut total, mut after) = (0, 0, 0);
    if unsafe { QueryUnbiasedInterruptTime(&mut before) } == 0 {
        return None;
    }
    unsafe { QueryInterruptTime(&mut total) };
    if unsafe { QueryUnbiasedInterruptTime(&mut after) } == 0 {
        return None;
    }
    Some((before / 10_000, total / 10_000, after / 10_000))
}

#[cfg(not(any(windows, target_os = "macos")))]
fn counters() -> Option<(u64, u64, u64)> {
    None
}

pub(super) fn suspended_ms() -> Option<u64> {
    let (before, total, after) = counters()?;
    if after.checked_sub(before)? > 50 {
        return None;
    }
    total.checked_sub(before)
}

#[cfg(all(test, any(windows, target_os = "macos")))]
#[test]
fn operating_system_provides_a_suspend_counter() {
    assert!((0..3).any(|_| suspended_ms().is_some()));
}
