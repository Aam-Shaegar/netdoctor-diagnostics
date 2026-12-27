CREATE VIEW account_activity WITH (security_barrier=true) AS
SELECT e.org,e.seq,e.at,e.kind,u.login AS author,t.login AS subject,
    CASE
        WHEN e.kind IN ('company.updated','policy.updated','team.mfa_required','team.mfa_optional')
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
        'company.updated','policy.updated','team.mfa_required','team.mfa_optional',
        'session.created','session.revoked','session.confirmed','staff.disconnected',
        'staff.created','staff.rotated','staff.changed','staff.activated','cases.reassigned',
        'invitation.created','invitation.withdrawn','invitation.claimed',
        'organization.created','organization.bootstrap','organization.upgraded',
        'organization.resume','organization.suspend','organization.fence',
        'organization.exported','organization.retired'
    );

CREATE INDEX sessions_by_staff ON sessions(org,staff_id,expires_at) WHERE revoked_at IS NULL;
