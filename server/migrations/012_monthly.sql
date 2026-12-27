CREATE INDEX case_month ON cases(org,opened_at) WHERE status<>'cancelled';
CREATE INDEX observation_case ON observations(org,case_id,receipt_id);
CREATE INDEX service_period ON service_events(org,period) INCLUDE (cancelled_at,line);
