use super::Desktop;
use crate::adapters::Probes;
use crate::adapters::company::{Companies, Company};
use crate::domain::{DeliveryState, Fault, Result, SECOND};
use crate::ports::DeliveryStore;
use crate::repository::LocalDb;
use crate::service::{Clock, EpisodeStore};
use serde_json::{Value, json};
use std::fs;
use uuid::Uuid;

pub(super) struct Offer {
    id: Uuid,
    started: u64,
    company: Company,
}

impl Desktop {
    pub(super) fn sweep(&self, now: u64) -> Result<()> {
        for id in self.companies.directory().map(Some).chain([None]) {
            if id == self.companies.active() {
                continue;
            }
            let mut db = LocalDb::open(&Companies::history(&self.home, id)?)?;
            db.purge(now)?;
            db.expire(now)?;
        }
        Ok(())
    }

    fn can_change(&mut self) -> Result<()> {
        if self.directory_error {
            return Err(Fault::CompanyDirectory);
        }
        if Probes::fixed() {
            return Err(Fault::CompanyFixed);
        }
        self.db.expire(self.clock.utc_ms())?;
        if self.active.is_some()
            || self
                .db
                .transfers()?
                .iter()
                .any(|t| t.state == DeliveryState::Queued)
        {
            return Err(Fault::CompanyBusy);
        }
        Ok(())
    }

    pub(super) fn inspect_company(&mut self, address: &str) -> Result<Value> {
        self.offer = None;
        self.can_change()?;
        let company = Company::fetch(address)?;
        let id = Uuid::new_v4();
        let preview = json!({"proposal":id,"company":company,"compatible":company.compatible()});
        self.offer = Some(Offer {
            id,
            started: self.clock.mono_ms(),
            company,
        });
        Ok(preview)
    }

    pub(super) fn connect_company(&mut self, id: Uuid) -> Result<()> {
        let offer = self.offer.take().ok_or(Fault::Consent)?;
        if id != offer.id || self.clock.mono_ms().saturating_sub(offer.started) > 300 * SECOND {
            return Err(Fault::Consent);
        }
        let mut next = self.companies.clone();
        next.connect(offer.company)?;
        self.switch(next)
    }

    pub(super) fn select_company(&mut self, id: Option<String>) -> Result<()> {
        let mut next = self.companies.clone();
        next.select(id)?;
        self.switch(next)
    }

    fn switch(&mut self, next: Companies) -> Result<()> {
        self.can_change()?;
        let (probes, support) = Probes::connect(&self.interface, next.current())?;
        let file = Companies::history(&self.home, next.active())?;
        let mut db = LocalDb::open(&file)?;
        let recovered = db.recover(self.clock.utc_ms())?;
        next.save(&self.home)?;
        self.db = db;
        self.probes = probes;
        self.support = support;
        self.companies = next;
        self.offer = None;
        self.preview = None;
        self.last = None;
        self.retry_ms = Some(0);
        self.maintenance_ms = 0;
        self.problem = (recovered > 0).then(|| "Прерванная запись сохранена в истории".to_owned());
        Ok(())
    }

    pub(super) fn forget_company(&mut self, id: &str) -> Result<()> {
        self.can_change()?;
        let mut next = self.companies.clone();
        next.forget(id)?;
        let file = Companies::history(&self.home, Some(id))?;
        let mut db = LocalDb::open(&file)?;
        let now = self.clock.utc_ms();
        db.purge(now)?;
        db.expire(now)?;
        if !db.list(now)?.is_empty()
            || db
                .transfers()?
                .iter()
                .any(|t| !matches!(t.state, DeliveryState::Erased | DeliveryState::Rejected))
        {
            return Err(Fault::CompanyInUse);
        }
        drop(db);
        let dir = file.parent().ok_or(Fault::Storage)?;
        fs::remove_file(&file).map_err(|_| Fault::Storage)?;
        fs::remove_dir(dir).map_err(|_| Fault::Storage)?;
        next.save(&self.home)?;
        self.companies = next;
        self.offer = None;
        Ok(())
    }
}
