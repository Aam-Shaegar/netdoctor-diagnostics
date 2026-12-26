use super::{endpoint, http};
use crate::domain::*;
use crate::service::{Envelope, ReportSender};
use reqwest::{
    Url,
    blocking::{RequestBuilder, Response},
};
use std::io::Read;
use std::time::Duration;
use uuid::Uuid;

pub struct Support(Url);

fn response(request: RequestBuilder) -> Result<Response> {
    let reply = request.send().map_err(|_| Fault::Unavailable)?;
    match reply.status().as_u16() {
        200 | 204 => Ok(reply),
        404 => Err(Fault::NotFound),
        400 | 401 | 403 | 409 | 410 | 413 | 422 => Err(Fault::Grant),
        _ => Err(Fault::Unavailable),
    }
}

fn receipt(request: RequestBuilder) -> Result<Receipt> {
    let mut buffer = Vec::new();
    response(request)?
        .take(1025)
        .read_to_end(&mut buffer)
        .map_err(|_| Fault::Unavailable)?;
    if buffer.len() > 1024 {
        return Err(Fault::Unavailable);
    }
    serde_json::from_slice(&buffer).map_err(|_| Fault::Unavailable)
}

impl Support {
    pub fn configured() -> Result<Self> {
        endpoint(option_env!("ND_SERVER").unwrap_or("http://127.0.0.1:8710")).map(Self)
    }

    pub fn origin(&self) -> &str {
        self.0.as_str()
    }

    fn url(&self, route: &str) -> Url {
        let mut url = self.0.clone();
        url.set_path(&format!("api/v1/{route}"));
        url
    }
}

impl ReportSender for Support {
    fn send(&self, body: &Envelope) -> Result<Receipt> {
        let request = http(Duration::from_secs(4))?
            .post(self.url("reports"))
            .header("Idempotency-Key", body.key.to_string())
            .header("X-ND-Client", env!("CARGO_PKG_VERSION"))
            .json(body);
        receipt(request).map_err(|err| {
            if matches!(err, Fault::NotFound) {
                Fault::Unavailable
            } else {
                err
            }
        })
    }

    fn locate(&self, operation: Uuid, key: &str) -> Result<Receipt> {
        receipt(
            http(Duration::from_secs(4))?
                .post(self.url(&format!("report-operations/{operation}/receipt")))
                .bearer_auth(key),
        )
    }

    fn abort(&self, operation: Uuid, key: &str) -> Result<()> {
        response(
            http(Duration::from_secs(4))?
                .delete(self.url(&format!("report-operations/{operation}")))
                .bearer_auth(key),
        )?;
        Ok(())
    }

    fn revoke(&self, id: Uuid, key: &str, erase: bool) -> Result<()> {
        let client = http(Duration::from_secs(4))?;
        let builder = if erase {
            client.delete(self.url(&format!("reports/{id}")))
        } else {
            client.post(self.url(&format!("reports/{id}/revoke")))
        };
        response(builder.bearer_auth(key))?;
        Ok(())
    }
}
