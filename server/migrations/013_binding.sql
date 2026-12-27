ALTER TABLE organizations ADD COLUMN key_binding bytea
    CHECK (key_binding IS NULL OR octet_length(key_binding)=32);
