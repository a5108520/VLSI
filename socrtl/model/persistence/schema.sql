-- socrtl design database, schema version 3 (v2: connectivity model, v3: expression trees).
--
-- Every row is scoped by snapshot_id; (snapshot_id, id) is the primary key and
-- `id` is the deterministic design-object ID (never a rowid). Key columns are
-- promoted for querying/indexing; the complete entity is kept losslessly in
-- `data` (JSON) so snapshots load back into the Pydantic model unchanged.
--
-- Immutability: the triggers (generated in store.py from the table list below)
-- reject UPDATE/DELETE on every table and INSERT into a sealed snapshot. A
-- snapshot is inserted unsealed, filled, then sealed (0 -> 1) in ONE transaction.

CREATE TABLE IF NOT EXISTS snapshots (
    snapshot_id   TEXT PRIMARY KEY,
    status        TEXT NOT NULL CHECK (status IN ('ok', 'failed')),
    project_name  TEXT NOT NULL,
    top           TEXT NOT NULL,
    tool_version  TEXT NOT NULL,
    input_hash    TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    sealed        INTEGER NOT NULL DEFAULT 0 CHECK (sealed IN (0, 1)),
    data          TEXT NOT NULL            -- {"project": ..., "compilation": ...}
);

CREATE TABLE IF NOT EXISTS source_files (
    snapshot_id TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id          TEXT NOT NULL,
    path        TEXT NOT NULL,
    rel_path    TEXT NOT NULL,
    sha256      TEXT NOT NULL,
    origin      TEXT NOT NULL,
    data        TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id)
);

CREATE TABLE IF NOT EXISTS source_regions (
    snapshot_id TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id          TEXT NOT NULL,
    file_id     TEXT NOT NULL,
    start_byte  INTEGER NOT NULL,
    end_byte    INTEGER NOT NULL,
    origin      TEXT NOT NULL,
    data        TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id, file_id) REFERENCES source_files(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS ix_regions_file ON source_regions(snapshot_id, file_id, start_byte);

CREATE TABLE IF NOT EXISTS definitions (
    snapshot_id TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id          TEXT NOT NULL,
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL,
    region_id   TEXT,
    data        TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id, region_id) REFERENCES source_regions(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS ix_definitions_name ON definitions(snapshot_id, name);

CREATE TABLE IF NOT EXISTS ports (
    snapshot_id   TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id            TEXT NOT NULL,
    definition_id TEXT NOT NULL,
    name          TEXT NOT NULL,
    direction     TEXT NOT NULL,
    idx           INTEGER NOT NULL,
    region_id     TEXT,
    data          TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id, definition_id) REFERENCES definitions(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS ix_ports_def ON ports(snapshot_id, definition_id, idx);

CREATE TABLE IF NOT EXISTS parameters (
    snapshot_id   TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id            TEXT NOT NULL,
    definition_id TEXT NOT NULL,
    name          TEXT NOT NULL,
    region_id     TEXT,
    data          TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id, definition_id) REFERENCES definitions(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS ix_parameters_def ON parameters(snapshot_id, definition_id);

CREATE TABLE IF NOT EXISTS signals (
    snapshot_id   TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id            TEXT NOT NULL,
    definition_id TEXT NOT NULL,
    name          TEXT NOT NULL,
    kind          TEXT NOT NULL,
    port_id       TEXT,
    region_id     TEXT,
    data          TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id, definition_id) REFERENCES definitions(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS ix_signals_def ON signals(snapshot_id, definition_id, name);

CREATE TABLE IF NOT EXISTS processes (
    snapshot_id   TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id            TEXT NOT NULL,
    definition_id TEXT NOT NULL,
    kind          TEXT NOT NULL,
    region_id     TEXT,
    data          TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id, definition_id) REFERENCES definitions(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE IF NOT EXISTS instances (
    snapshot_id   TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id            TEXT NOT NULL,
    path          TEXT NOT NULL,
    parent_id     TEXT,
    definition_id TEXT NOT NULL,
    is_top        INTEGER NOT NULL,
    region_id     TEXT,
    data          TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    UNIQUE (snapshot_id, path),
    FOREIGN KEY (snapshot_id, definition_id) REFERENCES definitions(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (snapshot_id, parent_id) REFERENCES instances(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS ix_instances_parent ON instances(snapshot_id, parent_id);

-- One row per expression-tree node. Roots have owner_id (binding / assignment) and role.
-- Exact source anchors of every module definition (port list, header, declarations).
CREATE TABLE IF NOT EXISTS definition_syntax (
    snapshot_id   TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id            TEXT NOT NULL,
    definition_id TEXT NOT NULL,
    ports_style   TEXT NOT NULL,
    data          TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id, definition_id) REFERENCES definitions(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);

-- Every textual reference to a net/variable/port (conditions included), for rename/remove safety.
CREATE TABLE IF NOT EXISTS endpoint_references (
    snapshot_id          TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id                   TEXT NOT NULL,
    definition_id        TEXT NOT NULL,
    target_definition_id TEXT,
    target_name          TEXT,
    region_id            TEXT,
    hierarchical         INTEGER NOT NULL,
    data                 TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id, definition_id) REFERENCES definitions(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS ix_refs_target ON endpoint_references(snapshot_id, target_definition_id, target_name);

-- Exact source anchors of every instantiation (statement, module name, #(...), parens, items).
CREATE TABLE IF NOT EXISTS instance_syntax (
    snapshot_id             TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id                      TEXT NOT NULL,
    instance_id             TEXT NOT NULL,
    statement_region_id     TEXT,
    instances_in_statement  INTEGER NOT NULL,
    data                    TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id, instance_id) REFERENCES instances(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);

-- One row per expression-tree node. Roots have owner_id (binding / assignment) and role.
CREATE TABLE IF NOT EXISTS expressions (
    snapshot_id TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id          TEXT NOT NULL,
    kind        TEXT NOT NULL,
    text        TEXT,
    region_id   TEXT,
    owner_id    TEXT,
    role        TEXT,
    endpoint_id TEXT,
    width       INTEGER,
    data        TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id)
);
CREATE INDEX IF NOT EXISTS ix_expr_owner ON expressions(snapshot_id, owner_id);
CREATE INDEX IF NOT EXISTS ix_expr_endpoint ON expressions(snapshot_id, endpoint_id);

CREATE TABLE IF NOT EXISTS expression_operands (
    snapshot_id   TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id            TEXT NOT NULL,
    expression_id TEXT NOT NULL,
    ordinal       INTEGER NOT NULL,
    operand_id    TEXT NOT NULL,
    data          TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id, expression_id) REFERENCES expressions(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS ix_operands_expr ON expression_operands(snapshot_id, expression_id, ordinal);

CREATE TABLE IF NOT EXISTS port_connections (
    snapshot_id   TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id            TEXT NOT NULL,
    instance_id   TEXT NOT NULL,
    port_name     TEXT NOT NULL,
    port_id       TEXT,
    expression_id TEXT,
    region_id     TEXT,
    data          TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id, instance_id) REFERENCES instances(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS ix_conn_instance ON port_connections(snapshot_id, instance_id);

CREATE TABLE IF NOT EXISTS data_types (
    snapshot_id TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id          TEXT NOT NULL,
    text        TEXT NOT NULL,
    width       INTEGER,
    signed      INTEGER NOT NULL,
    data        TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id)
);

CREATE TABLE IF NOT EXISTS instance_parameters (
    snapshot_id TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id          TEXT NOT NULL,
    instance_id TEXT NOT NULL,
    name        TEXT NOT NULL,
    value       TEXT NOT NULL,
    data        TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id, instance_id) REFERENCES instances(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS ix_iparams_inst ON instance_parameters(snapshot_id, instance_id);

-- One electrical object in one elaborated instance. id = 'ep:<hierarchical path>'.
CREATE TABLE IF NOT EXISTS endpoints (
    snapshot_id  TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id           TEXT NOT NULL,
    instance_id  TEXT NOT NULL,
    kind         TEXT NOT NULL CHECK (kind IN
        ('PORT','NET','VARIABLE','INTERFACE_INSTANCE','INTERFACE_MEMBER','CONSTANT')),
    name         TEXT NOT NULL,
    path         TEXT NOT NULL,
    direction    TEXT,
    data_type_id TEXT,
    width        INTEGER,
    region_id    TEXT,
    data         TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    UNIQUE (snapshot_id, path),
    FOREIGN KEY (snapshot_id, instance_id) REFERENCES instances(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS ix_endpoints_inst ON endpoints(snapshot_id, instance_id, name);

-- Contiguous-range connectivity: source[source_lsb +: width] -> target[target_lsb +: width].
-- Never one row per bit. lsb/width are NULL only for mapping = 'UNKNOWN'.
CREATE TABLE IF NOT EXISTS connectivity_edges (
    snapshot_id TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id          TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN
        ('PORT_BINDING','CONTINUOUS_ASSIGNMENT','PROCEDURAL_ASSIGNMENT','ALIAS',
         'CONSTANT_DRIVE','INTERFACE_BINDING','MODPORT_BINDING','BIDIRECTIONAL')),
    layer       TEXT NOT NULL CHECK (layer IN ('HIERARCHICAL','RESOLVED')),
    source_id   TEXT NOT NULL,
    source_lsb  INTEGER,
    target_id   TEXT NOT NULL,
    target_lsb  INTEGER,
    width       INTEGER,
    target_width INTEGER,
    mapping     TEXT NOT NULL CHECK (mapping IN
        ('DIRECT','REVERSED','TRUNCATED','ZERO_EXTENDED','SIGN_EXTENDED','REPLICATED',
         'CONCATENATED','CAST','UNKNOWN')),
    binding_id  TEXT,
    region_id   TEXT,
    data        TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id, source_id) REFERENCES endpoints(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (snapshot_id, target_id) REFERENCES endpoints(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS ix_edges_src ON connectivity_edges(snapshot_id, source_id);
CREATE INDEX IF NOT EXISTS ix_edges_dst ON connectivity_edges(snapshot_id, target_id);

CREATE TABLE IF NOT EXISTS endpoint_connectivity_summary (
    snapshot_id    TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id             TEXT NOT NULL,            -- the endpoint id
    width          INTEGER,
    in_edges       INTEGER NOT NULL,
    out_edges      INTEGER NOT NULL,
    has_unknown_in INTEGER NOT NULL,
    has_const_in   INTEGER NOT NULL,
    fully_driven   INTEGER,                  -- NULL = undecidable (unknown edges present)
    data           TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id, id) REFERENCES endpoints(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);

-- Logical interfaces (Phase F): reference endpoints; derived from SV interfaces, manifests,
-- user declarations and naming rules, in that priority order.
CREATE TABLE IF NOT EXISTS interface_groups (
    snapshot_id TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id          TEXT NOT NULL,
    instance_id TEXT NOT NULL,
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL,
    protocol    TEXT NOT NULL,
    role        TEXT,
    source      TEXT NOT NULL,
    data        TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id, instance_id) REFERENCES instances(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS ix_ifgroups_inst ON interface_groups(snapshot_id, instance_id);

-- Populated by the check engine (Phase D); defined now so the schema is stable.
CREATE TABLE IF NOT EXISTS check_findings (
    snapshot_id TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id          TEXT NOT NULL,
    check_id    TEXT NOT NULL,
    severity    TEXT NOT NULL,
    category    TEXT NOT NULL,
    instance_id TEXT,
    endpoint_id TEXT,
    region_id   TEXT,
    fingerprint TEXT NOT NULL,
    data        TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id)
);
CREATE INDEX IF NOT EXISTS ix_findings_check ON check_findings(snapshot_id, check_id, severity);

CREATE TABLE IF NOT EXISTS diagnostics (
    snapshot_id TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id          TEXT NOT NULL,
    severity    TEXT NOT NULL,
    stage       TEXT NOT NULL,
    code        TEXT NOT NULL,
    region_id   TEXT,
    data        TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id)
);

-- Names used by the SoC Builder spec, over the Milestone-1 tables (no renames).
CREATE VIEW IF NOT EXISTS compilation_snapshot AS SELECT * FROM snapshots WHERE sealed = 1;

CREATE VIEW IF NOT EXISTS formal_declaration AS
    SELECT snapshot_id, id, definition_id, name, 'PORT' AS formal_kind,
           direction AS detail, region_id FROM ports
    UNION ALL
    SELECT snapshot_id, id, definition_id, name, 'PARAMETER' AS formal_kind,
           NULL AS detail, region_id FROM parameters;

CREATE VIEW IF NOT EXISTS port_binding AS SELECT * FROM port_connections;

-- Which snapshot each compile produced, in order. Snapshots are immutable and a recompile of an
-- unchanged (or restored) tree REUSES an older snapshot; "latest" must still mean "what the last
-- compile produced", so the order of compiles is recorded here (this table is deliberately mutable).
CREATE TABLE IF NOT EXISTS compile_log (
    seq         INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id TEXT NOT NULL
);

-- Named, mutable user artifacts that are NOT part of a snapshot: selection sets and export plans.
CREATE TABLE IF NOT EXISTS artifacts (
    kind        TEXT NOT NULL,
    name        TEXT NOT NULL,
    snapshot_id TEXT,
    created     TEXT NOT NULL,
    body        TEXT NOT NULL,
    PRIMARY KEY (kind, name)
);

-- Snapshots being discarded (cleanup / a superseded working snapshot). A snapshot is never modified; the delete
-- triggers let a WHOLE snapshot go only while its id is listed here, inside SnapshotStore.discard's transaction.
CREATE TABLE IF NOT EXISTS snapshot_discards (
    snapshot_id TEXT PRIMARY KEY
);

-- Older snapshots, stored compressed: the whole snapshot (its DesignModel as JSON) in ONE block instead of rows in the
-- tables above (about 25x smaller). Only the latest snapshot keeps its rows. The content is the same: SnapshotStore.load
-- reads either form; a snapshot is archived only after its block was read back and found identical.
CREATE TABLE IF NOT EXISTS snapshot_archive (
    snapshot_id TEXT PRIMARY KEY REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    codec       TEXT NOT NULL,                 -- zlib (of the model's JSON)
    raw_bytes   INTEGER NOT NULL,
    files       TEXT NOT NULL,                 -- [[rel_path, path, sha256], ...]: its source files, without unpacking
    data        BLOB NOT NULL
);

-- Snapshots saved by SoC Builder 2026.12.26 and later: every table of the snapshot as compressed chunks of about 20,000
-- objects (the JSON of a list of them, zlib), in id order. No per-row tables, indexes or JSON copies: a 125k-instance
-- design took 176 GB as rows. SnapshotStore.load reads this form, the rows above (older databases) and snapshot_archive.
CREATE TABLE IF NOT EXISTS snapshot_chunks (
    snapshot_id TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    tbl         TEXT NOT NULL,                 -- the DesignModel field (endpoints, expressions, edges, ...)
    seq         INTEGER NOT NULL,              -- chunk order within the field
    n           INTEGER NOT NULL,              -- objects in the chunk
    raw_bytes   INTEGER NOT NULL,
    data        BLOB NOT NULL,                 -- zlib of the JSON list
    PRIMARY KEY (snapshot_id, tbl, seq)
);

-- Control structure of procedural blocks (events, if / case, assignment references), one row per process of an instance.
CREATE TABLE IF NOT EXISTS process_trees (
    snapshot_id TEXT NOT NULL REFERENCES snapshots(snapshot_id) DEFERRABLE INITIALLY DEFERRED,
    id          TEXT NOT NULL,
    instance_id TEXT NOT NULL,
    process     INTEGER NOT NULL,
    kind        TEXT NOT NULL,
    region_id   TEXT,
    data        TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, id),
    FOREIGN KEY (snapshot_id, instance_id) REFERENCES instances(snapshot_id, id)
        DEFERRABLE INITIALLY DEFERRED
);
CREATE INDEX IF NOT EXISTS ix_ptrees_inst ON process_trees(snapshot_id, instance_id);

PRAGMA user_version = 10;
