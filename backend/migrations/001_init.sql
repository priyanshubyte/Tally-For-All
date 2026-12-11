-- UniMisk Tally Integration: initial schema.
-- Runs as the database owner. The application connects as tally_app, which is
-- subject to row level security (RLS). Everything lives in the "tally" schema, which
-- Supabase's REST API (PostgREST) does not expose.

CREATE SCHEMA tally;
SET LOCAL search_path = tally;

CREATE TABLE plans (
    code               text PRIMARY KEY,
    name               text NOT NULL,
    max_companies      int  NOT NULL,
    max_txn_per_month  int  NOT NULL,
    max_members        int  NOT NULL
);
INSERT INTO plans VALUES
    ('trial',    'Trial',    1,  200,   3),
    ('standard', 'Standard', 3,  5000,  10),
    ('business', 'Business', 20, 100000, 50);

CREATE TABLE organisations (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name           text NOT NULL,
    plan_code      text NOT NULL DEFAULT 'trial' REFERENCES plans(code),
    status         text NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended')),
    retention_days int  NOT NULL DEFAULT 90 CHECK (retention_days BETWEEN 7 AND 3650),
    created_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE memberships (
    org_id     uuid NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
    user_id    uuid NOT NULL,
    email      text NOT NULL,
    role       text NOT NULL CHECK (role IN ('owner','admin','accountant','developer','viewer')),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (org_id, user_id)
);

CREATE TABLE invitations (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id      uuid NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
    email       text NOT NULL,
    role        text NOT NULL CHECK (role IN ('admin','accountant','developer','viewer')),
    token_hash  text NOT NULL UNIQUE,
    expires_at  timestamptz NOT NULL,
    accepted_at timestamptz
);

CREATE TABLE platform_admins (
    user_id    uuid PRIMARY KEY,
    email      text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE pairing_codes (
    code_hash  text PRIMARY KEY,
    org_id     uuid NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
    created_by uuid NOT NULL,
    expires_at timestamptz NOT NULL,
    used_at    timestamptz
);

CREATE TABLE connectors (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id         uuid NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
    machine_name   text NOT NULL,
    version        text NOT NULL,
    token_hash     text NOT NULL UNIQUE,
    revoked_at     timestamptz,
    last_seen_at   timestamptz,
    tally_reachable boolean NOT NULL DEFAULT false,
    tally_message  text,
    queue_depth    int NOT NULL DEFAULT 0,
    open_companies jsonb NOT NULL DEFAULT '[]',
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, org_id)
);

CREATE TABLE tally_companies (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id           uuid NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
    connector_id     uuid NOT NULL,
    name             text NOT NULL,
    modules          text[] NOT NULL DEFAULT '{ledger,sales_invoice,receipt,payment}',
    source_of_truth  text NOT NULL DEFAULT 'tally' CHECK (source_of_truth IN ('tally','platform')),
    require_approval boolean NOT NULL DEFAULT true,
    active           boolean NOT NULL DEFAULT false,
    ledgers_synced_at timestamptz,
    created_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (connector_id, name),
    UNIQUE (id, org_id),
    FOREIGN KEY (connector_id, org_id) REFERENCES connectors(id, org_id) ON DELETE CASCADE
);

-- Ledger names and groups only: no balances or transaction history.
CREATE TABLE tally_ledgers (
    org_id     uuid NOT NULL,
    company_id uuid NOT NULL,
    name       text NOT NULL,
    parent     text NOT NULL DEFAULT '',
    PRIMARY KEY (company_id, name),
    FOREIGN KEY (company_id, org_id) REFERENCES tally_companies(id, org_id) ON DELETE CASCADE
);

CREATE TABLE mappings (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id      uuid NOT NULL,
    company_id  uuid NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('party','sales_account','tax','bank_cash','voucher_type')),
    source_key  text NOT NULL,
    target      text,
    approved_by uuid,
    approved_at timestamptz,
    UNIQUE (company_id, kind, source_key),
    FOREIGN KEY (company_id, org_id) REFERENCES tally_companies(id, org_id) ON DELETE CASCADE
);

CREATE TABLE transactions (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id           uuid NOT NULL,
    company_id       uuid NOT NULL,
    type             text NOT NULL CHECK (type IN ('ledger','sales_invoice','receipt','payment')),
    external_id      text NOT NULL,
    payload          jsonb,               -- cleared by the retention job
    payload_hash     text NOT NULL,
    txn_date         date,
    amount           numeric(18,2),
    status           text NOT NULL CHECK (status IN
                       ('needs_mapping','pending_approval','queued','processing','succeeded','failed','cancelled')),
    status_detail    text,
    error_code       text,
    attempts         int NOT NULL DEFAULT 0,
    tally_voucher_id text,
    verified         boolean NOT NULL DEFAULT false,
    reconcile_state  text CHECK (reconcile_state IN ('matched','missing','mismatch')),
    source           text NOT NULL DEFAULT 'api',
    created_at       timestamptz NOT NULL DEFAULT now(),
    updated_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (company_id, type, external_id),
    UNIQUE (id, org_id),
    FOREIGN KEY (company_id, org_id) REFERENCES tally_companies(id, org_id) ON DELETE CASCADE
);
CREATE INDEX transactions_org_created ON transactions (org_id, created_at DESC);

-- Work handed to connectors.
CREATE TABLE connector_jobs (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id         uuid NOT NULL,
    connector_id   uuid NOT NULL,
    company_id     uuid NOT NULL,
    transaction_id uuid,
    kind           text NOT NULL CHECK (kind IN ('list_ledgers','post_ledger','post_voucher','reconcile')),
    data           jsonb NOT NULL DEFAULT '{}',
    status         text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','leased','done','failed')),
    attempts       int NOT NULL DEFAULT 0,
    available_at   timestamptz NOT NULL DEFAULT now(),
    lease_until    timestamptz,
    result         jsonb,
    created_at     timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (company_id, org_id) REFERENCES tally_companies(id, org_id) ON DELETE CASCADE,
    FOREIGN KEY (transaction_id, org_id) REFERENCES transactions(id, org_id) ON DELETE CASCADE
);
CREATE INDEX connector_jobs_pick ON connector_jobs (connector_id, status, available_at);

CREATE TABLE api_keys (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id       uuid NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
    name         text NOT NULL,
    prefix       text NOT NULL,
    key_hash     text NOT NULL UNIQUE,
    scopes       text[] NOT NULL,
    created_at   timestamptz NOT NULL DEFAULT now(),
    expires_at   timestamptz,
    revoked_at   timestamptz,
    last_used_at timestamptz
);

CREATE TABLE webhooks (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id     uuid NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
    url        text NOT NULL,
    secret     text NOT NULL,
    events     text[] NOT NULL,
    active     boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (id, org_id)
);

CREATE TABLE webhook_deliveries (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id      uuid NOT NULL,
    webhook_id  uuid NOT NULL,
    event       text NOT NULL,
    body        jsonb NOT NULL,
    status      text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','delivered','failed')),
    attempts    int NOT NULL DEFAULT 0,
    next_at     timestamptz NOT NULL DEFAULT now(),
    last_error  text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (webhook_id, org_id) REFERENCES webhooks(id, org_id) ON DELETE CASCADE
);

CREATE TABLE inbound_sources (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id     uuid NOT NULL,
    company_id uuid NOT NULL,
    name       text NOT NULL,
    type       text NOT NULL CHECK (type IN ('ledger','sales_invoice','receipt','payment')),
    field_map  jsonb NOT NULL DEFAULT '{}',   -- our field -> their field
    secret     text NOT NULL,
    active     boolean NOT NULL DEFAULT true,
    FOREIGN KEY (company_id, org_id) REFERENCES tally_companies(id, org_id) ON DELETE CASCADE
);

CREATE TABLE support_tickets (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id     uuid NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
    created_by uuid NOT NULL,
    subject    text NOT NULL,
    message    text NOT NULL,
    reply      text,
    status     text NOT NULL DEFAULT 'open' CHECK (status IN ('open','answered','closed')),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE api_usage (
    org_id uuid NOT NULL REFERENCES organisations(id) ON DELETE CASCADE,
    day    date NOT NULL,
    calls  bigint NOT NULL DEFAULT 0,
    PRIMARY KEY (org_id, day)
);

CREATE TABLE audit_logs (
    id         bigserial PRIMARY KEY,
    at         timestamptz NOT NULL DEFAULT now(),
    org_id     uuid,
    actor_type text NOT NULL,
    actor_id   text NOT NULL,
    action     text NOT NULL,
    target     text,
    detail     jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX audit_logs_org ON audit_logs (org_id, at DESC);

CREATE FUNCTION audit_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_logs is append-only';
END $$;
CREATE TRIGGER audit_no_change BEFORE UPDATE OR DELETE ON audit_logs
    FOR EACH ROW EXECUTE FUNCTION audit_immutable();
CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON audit_logs
    FOR EACH STATEMENT EXECUTE FUNCTION audit_immutable();

-- Grants and row level security ------------------------------------------------
GRANT USAGE ON SCHEMA tally TO tally_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA tally TO tally_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA tally TO tally_app;
REVOKE UPDATE, DELETE ON audit_logs FROM tally_app;
REVOKE INSERT, UPDATE, DELETE ON plans FROM tally_app;

REVOKE ALL ON SCHEMA tally FROM PUBLIC;
GRANT USAGE ON SCHEMA tally TO tally_app;

CREATE FUNCTION app_org() RETURNS uuid LANGUAGE sql STABLE AS
    $$ SELECT NULLIF(current_setting('app.org_id', true), '')::uuid $$;
CREATE FUNCTION app_system() RETURNS boolean LANGUAGE sql STABLE AS
    $$ SELECT coalesce(current_setting('app.system', true), '') = 'on' $$;

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['memberships','invitations','pairing_codes','connectors','tally_companies',
        'tally_ledgers','mappings','transactions','connector_jobs','api_keys','webhooks',
        'webhook_deliveries','inbound_sources','support_tickets','api_usage','audit_logs']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('CREATE POLICY tenant ON %I USING (app_system() OR org_id = app_org())
                        WITH CHECK (app_system() OR org_id = app_org())', t);
    END LOOP;
END $$;
ALTER TABLE organisations ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON organisations USING (app_system() OR id = app_org())
    WITH CHECK (app_system() OR id = app_org());
