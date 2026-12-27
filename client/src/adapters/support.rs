use super::{company::Company, http};
use crate::domain::*;
use crate::service::{Envelope, ReportSender};
use reqwest::{
    Url,
    blocking::{RequestBuilder, Response},
};
use std::io::Read;
use std::time::Duration;
use uuid::Uuid;

pub struct Support {
    base: Url,
    company: Option<Company>,
}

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
    pub(super) fn new(base: Url) -> Self {
        Self {
            base,
            company: None,
        }
    }

    pub(super) fn assigned(mut self, company: Company) -> Self {
        self.base
            .set_path(&format!("api/v1/companies/{}/", company.installation));
        self.company = Some(company);
        self
    }

    pub fn display(&self) -> String {
        self.base.origin().ascii_serialization() + "/"
    }

    fn url(&self, route: &str) -> Result<Url> {
        let mut url = self.base.clone();
        if let Some(company) = &self.company {
            company.verify(route == "reports")?;
            url.set_path(&format!("{}{route}", self.base.path()));
        } else {
            url.set_path(&format!("api/v1/{route}"));
        }
        Ok(url)
    }
}

impl ReportSender for Support {
    fn origin(&self) -> &str {
        self.base.as_str()
    }

    fn lifetime(&self) -> u64 {
        self.company
            .as_ref()
            .map_or(crate::service::CODE_LIFETIME, |c| {
                u64::from(c.grant_seconds) * SECOND
            })
    }

    fn send(&self, body: &Envelope) -> Result<Receipt> {
        let request = http(Duration::from_secs(4))?
            .post(self.url("reports")?)
            .header("Idempotency-Key", body.key.to_string())
            .header("X-ND-Client", env!("CARGO_PKG_VERSION"))
            .json(body);
        let request = if let Some(company) = &self.company {
            request.header("X-ND-Retention-Days", company.report_days.to_string())
        } else {
            request
        };
        let now = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map_err(|_| Fault::Unavailable)?
            .as_millis();
        if now >= u128::from(body.permission.expires_ms) {
            return Err(Fault::Unavailable);
        }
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
                .post(self.url(&format!("report-operations/{operation}/receipt"))?)
                .bearer_auth(key),
        )
    }

    fn abort(&self, operation: Uuid, key: &str) -> Result<()> {
        response(
            http(Duration::from_secs(4))?
                .delete(self.url(&format!("report-operations/{operation}"))?)
                .bearer_auth(key),
        )?;
        Ok(())
    }

    fn revoke(&self, id: Uuid, key: &str, erase: bool) -> Result<()> {
        let client = http(Duration::from_secs(4))?;
        let builder = if erase {
            client.delete(self.url(&format!("reports/{id}"))?)
        } else {
            client.post(self.url(&format!("reports/{id}/revoke"))?)
        };
        response(builder.bearer_auth(key))?;
        Ok(())
    }
}
