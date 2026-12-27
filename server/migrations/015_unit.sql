CREATE TABLE accounting_units (
    org uuid PRIMARY KEY REFERENCES organizations,
    code text NOT NULL CHECK (code COLLATE "C" ~ '^[A-Z]{3}$'),
    digits smallint NOT NULL CHECK (digits BETWEEN 0 AND 4),
    registered_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE accounting_units ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON accounting_units USING (org=nullif(current_setting('netdoctor.org',true),'')::uuid);

CREATE OR REPLACE VIEW account_activity WITH (security_barrier=true) AS
SELECT e.org,e.seq,e.at,e.kind,u.login AS author,t.login AS subject,
    CASE
        WHEN e.kind IN ('accounting.unit','company.updated','policy.updated','team.mfa_required','team.mfa_optional')
            THEN 'settings'
        WHEN e.kind IN ('session.created','session.revoked','session.confirmed','staff.disconnected')
            THEN 'sessions'
        WHEN e.kind LIKE 'organization.%' THEN 'operation'
        ELSE 'people'
    END AS category
FROM audit_events e
LEFT JOIN staff u ON (u.org,u.id)=(e.org,e.actor)
LEFT JOIN staff t ON (t.org,t.id)=(e.org,e.object_id)
    AND e.kind IN ('staff.created','staff.rotated','staff.changed','staff.activated',
                   'staff.disconnected','cases.reassigned')
WHERE e.org=nullif(current_setting('netdoctor.org',true),'')::uuid
    AND e.kind IN (
        'accounting.unit','company.updated','policy.updated','team.mfa_required','team.mfa_optional',
        'session.created','session.revoked','session.confirmed','staff.disconnected',
        'staff.created','staff.rotated','staff.changed','staff.activated','cases.reassigned',
        'invitation.created','invitation.withdrawn','invitation.claimed',
        'organization.created','organization.bootstrap','organization.upgraded',
        'organization.resume','organization.suspend','organization.fence',
        'organization.exported','organization.retired'
    );
