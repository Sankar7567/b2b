"""Version 1 SQLite DDL schema for RADAR."""

SCHEMA_V1_STATEMENTS: list[str] = [
    """
    CREATE TABLE IF NOT EXISTS schema_migrations (
        version INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        applied_at TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS campaigns (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE,
        industry TEXT NOT NULL DEFAULT '',
        target_location TEXT NOT NULL DEFAULT '',
        campaign_description TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'ACTIVE'
            CHECK (status IN ('ACTIVE', 'PAUSED', 'COMPLETED', 'ARCHIVED'))
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS leads (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        business_name TEXT NOT NULL,
        industry TEXT NOT NULL DEFAULT '',
        sub_industry TEXT NOT NULL DEFAULT '',
        website TEXT NOT NULL DEFAULT '',
        domain TEXT NOT NULL DEFAULT '',
        city TEXT NOT NULL DEFAULT '',
        state TEXT NOT NULL DEFAULT '',
        country TEXT NOT NULL DEFAULT 'India',
        public_email TEXT NOT NULL DEFAULT '',
        public_phone TEXT NOT NULL DEFAULT '',
        contact_person TEXT NOT NULL DEFAULT '',
        contact_role TEXT NOT NULL DEFAULT '',
        source_url TEXT NOT NULL DEFAULT '',
        source_type TEXT NOT NULL DEFAULT 'manual',
        discovered_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        qualification_score INTEGER NOT NULL DEFAULT 0
            CHECK (qualification_score BETWEEN 0 AND 100),
        qualification_status TEXT NOT NULL DEFAULT 'Needs manual review',
        lifecycle_status TEXT NOT NULL DEFAULT 'NEW'
            CHECK (lifecycle_status IN (
                'NEW', 'RESEARCHING', 'QUALIFIED', 'DRAFT_READY', 'APPROVED',
                'CONTACTED', 'REPLIED', 'INTERESTED', 'DEMO_SCHEDULED',
                'PROPOSAL_SENT', 'NEGOTIATING', 'WON', 'LOST', 'DO_NOT_CONTACT'
            )),
        research_status TEXT NOT NULL DEFAULT 'NOT_STARTED'
            CHECK (research_status IN (
                'NOT_STARTED', 'IN_PROGRESS', 'COMPLETED', 'PARTIAL',
                'BLOCKED_ROBOTS', 'FAILED', 'NO_WEBSITE'
            )),
        notes TEXT NOT NULL DEFAULT '',
        campaign_id INTEGER NULL REFERENCES campaigns(id) ON DELETE SET NULL,
        is_demo INTEGER NOT NULL DEFAULT 0 CHECK (is_demo IN (0, 1)),
        score_breakdown_json TEXT NOT NULL DEFAULT '{}',
        research_summary TEXT NOT NULL DEFAULT '',
        last_researched_at TEXT NULL,
        last_research_error TEXT NOT NULL DEFAULT '',
        last_contacted_at TEXT NULL,
        won_confirmed_at TEXT NULL,
        won_notes TEXT NOT NULL DEFAULT '',
        follow_up_at TEXT NULL,
        follow_up_note TEXT NOT NULL DEFAULT ''
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_leads_domain ON leads(domain) WHERE domain != '';",
    "CREATE INDEX IF NOT EXISTS idx_leads_email ON leads(public_email) WHERE public_email != '';",
    "CREATE INDEX IF NOT EXISTS idx_leads_lifecycle ON leads(lifecycle_status);",
    "CREATE INDEX IF NOT EXISTS idx_leads_qual_score ON leads(qualification_score DESC);",
    "CREATE INDEX IF NOT EXISTS idx_leads_city_state ON leads(city, state);",
    "CREATE INDEX IF NOT EXISTS idx_leads_campaign ON leads(campaign_id);",
    "CREATE INDEX IF NOT EXISTS idx_leads_is_demo ON leads(is_demo);",
    """
    CREATE TABLE IF NOT EXISTS research_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
        page_url TEXT NOT NULL,
        page_title TEXT NOT NULL DEFAULT '',
        extracted_content TEXT NOT NULL DEFAULT '',
        observation TEXT NOT NULL DEFAULT '',
        evidence TEXT NOT NULL DEFAULT '',
        confidence TEXT NOT NULL DEFAULT 'medium'
            CHECK (confidence IN ('high', 'medium', 'low')),
        record_type TEXT NOT NULL DEFAULT 'observation'
            CHECK (record_type IN ('page', 'observation', 'hypothesis', 'ai_summary')),
        page_kind TEXT NOT NULL DEFAULT 'other',
        content_hash TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_research_lead ON research_records(lead_id);",
    "CREATE INDEX IF NOT EXISTS idx_research_url ON research_records(page_url);",
    """
    CREATE TABLE IF NOT EXISTS outreach_messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
        subject TEXT NOT NULL,
        body TEXT NOT NULL,
        channel TEXT NOT NULL DEFAULT 'email',
        variant TEXT NOT NULL DEFAULT 'standard'
            CHECK (variant IN ('short', 'standard', 'detailed', 'custom')),
        recipient_email TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'DRAFT'
            CHECK (status IN (
                'DRAFT', 'APPROVED', 'REJECTED', 'GMAIL_DRAFT_CREATED',
                'SENDING', 'SENT', 'FAILED', 'BLOCKED_SUPPRESSED'
            )),
        relevance_explanation TEXT NOT NULL DEFAULT '',
        validation_warnings_json TEXT NOT NULL DEFAULT '[]',
        generation_mode TEXT NOT NULL DEFAULT 'deterministic'
            CHECK (generation_mode IN ('deterministic', 'llm')),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        approved_at TEXT NULL,
        rejected_at TEXT NULL,
        rejection_reason TEXT NOT NULL DEFAULT '',
        sent_at TEXT NULL,
        provider_draft_id TEXT NOT NULL DEFAULT '',
        provider_message_id TEXT NOT NULL DEFAULT '',
        idempotency_key TEXT NULL UNIQUE,
        last_error TEXT NOT NULL DEFAULT ''
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_outreach_lead ON outreach_messages(lead_id);",
    "CREATE INDEX IF NOT EXISTS idx_outreach_status ON outreach_messages(status);",
    """
    CREATE TABLE IF NOT EXISTS crm_activities (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
        activity_type TEXT NOT NULL,
        description TEXT NOT NULL,
        metadata_json TEXT NOT NULL DEFAULT '{}',
        timestamp TEXT NOT NULL
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_activities_lead ON crm_activities(lead_id, timestamp DESC);",
    "CREATE INDEX IF NOT EXISTS idx_activities_type ON crm_activities(activity_type);",
    """
    CREATE TABLE IF NOT EXISTS suppression_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email TEXT NOT NULL DEFAULT '',
        business_domain TEXT NOT NULL DEFAULT '',
        reason TEXT NOT NULL DEFAULT 'Opt-out / do not contact',
        created_at TEXT NOT NULL,
        CHECK (email != '' OR business_domain != '')
    );
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_suppression_email ON suppression_records(email) WHERE email != '';",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_suppression_domain ON suppression_records(business_domain) WHERE business_domain != '';",
    """
    CREATE TABLE IF NOT EXISTS duplicate_reviews (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        incoming_payload_json TEXT NOT NULL,
        candidate_lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
        match_signals_json TEXT NOT NULL,
        match_type TEXT NOT NULL CHECK (match_type IN ('exact', 'ambiguous')),
        status TEXT NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'skipped', 'kept_separate', 'merged')),
        resolution_note TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        resolved_at TEXT NULL
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_dup_reviews_status ON duplicate_reviews(status);",
    """
    CREATE TABLE IF NOT EXISTS follow_ups (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
        due_at TEXT NOT NULL,
        note TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'open'
            CHECK (status IN ('open', 'done', 'cancelled')),
        created_at TEXT NOT NULL,
        completed_at TEXT NULL
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_followups_status_due ON follow_ups(status, due_at);",
    """
    CREATE TABLE IF NOT EXISTS http_cache (
        url TEXT PRIMARY KEY,
        final_url TEXT NOT NULL,
        status_code INTEGER NOT NULL,
        content_type TEXT NOT NULL DEFAULT '',
        body TEXT NOT NULL DEFAULT '',
        fetched_at TEXT NOT NULL,
        expires_at TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value_json TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    """,
]

SCHEMA_V2_STATEMENTS: list[str] = [
    "ALTER TABLE leads ADD COLUMN contact_verification_status TEXT NOT NULL DEFAULT 'missing';",
    "ALTER TABLE leads ADD COLUMN priority_tier TEXT NOT NULL DEFAULT 'LOW';",
    "ALTER TABLE leads ADD COLUMN discovery_query TEXT NOT NULL DEFAULT '';",
    "ALTER TABLE leads ADD COLUMN email_source_url TEXT NOT NULL DEFAULT '';",
    "CREATE INDEX IF NOT EXISTS idx_leads_priority_tier ON leads(priority_tier);",
    "CREATE INDEX IF NOT EXISTS idx_leads_verification ON leads(contact_verification_status);",
    """
    CREATE TABLE IF NOT EXISTS email_campaigns (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        daily_limit INTEGER NOT NULL DEFAULT 10 CHECK (daily_limit >= 1 AND daily_limit <= 200),
        variant TEXT NOT NULL DEFAULT 'standard'
            CHECK (variant IN ('short', 'standard', 'detailed', 'custom')),
        status TEXT NOT NULL DEFAULT 'DRAFT'
            CHECK (status IN ('DRAFT', 'READY', 'RUNNING', 'PAUSED', 'COMPLETED', 'STOPPED_ERROR')),
        created_at TEXT NOT NULL,
        launched_at TEXT NULL,
        completed_at TEXT NULL,
        last_error TEXT NOT NULL DEFAULT '',
        notes TEXT NOT NULL DEFAULT ''
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS campaign_recipients (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email_campaign_id INTEGER NOT NULL REFERENCES email_campaigns(id) ON DELETE CASCADE,
        lead_id INTEGER NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
        outreach_message_id INTEGER NOT NULL REFERENCES outreach_messages(id) ON DELETE CASCADE,
        recipient_email TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'PENDING'
            CHECK (status IN ('PENDING', 'SENT', 'FAILED', 'SKIPPED_SUPPRESSED', 'SKIPPED_DUPLICATE', 'STOPPED')),
        sent_at TEXT NULL,
        provider_message_id TEXT NOT NULL DEFAULT '',
        error_message TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL,
        UNIQUE(email_campaign_id, lead_id)
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_camp_recip_campaign ON campaign_recipients(email_campaign_id, status);",
    "CREATE INDEX IF NOT EXISTS idx_camp_recip_lead ON campaign_recipients(lead_id);",
]

SCHEMA_V3_STATEMENTS: list[str] = [
    "ALTER TABLE outreach_messages ADD COLUMN bounced_at TEXT NULL;",
    "ALTER TABLE outreach_messages ADD COLUMN bounce_reason TEXT NOT NULL DEFAULT '';",
]

SCHEMA_V4_STATEMENTS: list[str] = [
    "ALTER TABLE leads ADD COLUMN business_category TEXT NOT NULL DEFAULT '';",
    "ALTER TABLE leads ADD COLUMN industry_profile TEXT NOT NULL DEFAULT '';",
    "ALTER TABLE leads ADD COLUMN discovery_source TEXT NOT NULL DEFAULT '';",
    "ALTER TABLE leads ADD COLUMN contact_provenance TEXT NOT NULL DEFAULT '';",
    "CREATE INDEX IF NOT EXISTS idx_leads_industry_profile ON leads(industry_profile) WHERE industry_profile != '';",
    "CREATE INDEX IF NOT EXISTS idx_leads_business_category ON leads(business_category) WHERE business_category != '';",
    "CREATE INDEX IF NOT EXISTS idx_leads_discovery_source ON leads(discovery_source) WHERE discovery_source != '';",
    "ALTER TABLE campaigns ADD COLUMN industry_profile TEXT NOT NULL DEFAULT '';",
    "ALTER TABLE campaigns ADD COLUMN service_offer TEXT NOT NULL DEFAULT '';",
    "ALTER TABLE campaigns ADD COLUMN message_templates_json TEXT NOT NULL DEFAULT '[]';",
    "ALTER TABLE email_campaigns ADD COLUMN industry_profile TEXT NOT NULL DEFAULT '';",
    "ALTER TABLE email_campaigns ADD COLUMN service_offer TEXT NOT NULL DEFAULT '';",
    "CREATE INDEX IF NOT EXISTS idx_campaigns_industry_profile ON campaigns(industry_profile) WHERE industry_profile != '';",
    "CREATE INDEX IF NOT EXISTS idx_campaigns_service_offer ON campaigns(service_offer) WHERE service_offer != '';",
]
