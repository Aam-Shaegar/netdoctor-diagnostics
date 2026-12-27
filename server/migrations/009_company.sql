CREATE TABLE company_profiles (
    org uuid NOT NULL REFERENCES organizations,
    revision integer NOT NULL CHECK (revision>0),
    profile jsonb NOT NULL CHECK (jsonb_typeof(profile)='object' AND octet_length(profile::text)<=65536),
    changed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org,revision)
);
ALTER TABLE company_profiles ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON company_profiles USING (org=nullif(current_setting('netdoctor.org',true),'')::uuid);
