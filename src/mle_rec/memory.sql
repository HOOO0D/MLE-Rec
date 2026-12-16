CREATE TABLE IF NOT EXISTS mem.episodes(
    id TEXT PRIMARY KEY, campaign TEXT, iteration INTEGER, scope TEXT,
    backbone TEXT, dataset TEXT, task TEXT, signature TEXT, direction TEXT,
    facts TEXT, hypothesis TEXT, interpretation TEXT, projection TEXT, created_at TEXT,
    UNIQUE(campaign,iteration)
);
CREATE INDEX IF NOT EXISTS mem.by_subject ON episodes(backbone,dataset,task);
CREATE INDEX IF NOT EXISTS mem.by_edit ON episodes(scope,direction,signature);
CREATE TABLE IF NOT EXISTS mem.failures(
    episode TEXT REFERENCES episodes(id), attempt INTEGER, scope TEXT, kind TEXT, data TEXT,
    PRIMARY KEY(episode,attempt)
);
CREATE INDEX IF NOT EXISTS mem.by_failure ON failures(scope,kind);
CREATE TABLE IF NOT EXISTS mem.semantic(
    id TEXT PRIMARY KEY, scope TEXT, kind TEXT, evidence TEXT, statement TEXT, updated_at TEXT
);
CREATE TABLE IF NOT EXISTS mem.distillations(
    episode TEXT PRIMARY KEY, triggers TEXT, versions TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS mem.skills(
    id TEXT, version INTEGER, scope TEXT, status TEXT, data TEXT, PRIMARY KEY(id,version)
);
CREATE UNIQUE INDEX IF NOT EXISTS mem.one_active ON skills(id) WHERE status='ACTIVE';
CREATE TABLE IF NOT EXISTS mem.skill_events(
    id TEXT, version INTEGER, at TEXT, status TEXT, event TEXT, snapshot TEXT
);
CREATE TABLE IF NOT EXISTS mem.studies(
    id TEXT PRIMARY KEY, skill TEXT, version INTEGER, report TEXT
);
CREATE TABLE IF NOT EXISTS mem.external_sources(
    id TEXT PRIMARY KEY, kind TEXT, citation TEXT, summary TEXT, keywords TEXT
);
