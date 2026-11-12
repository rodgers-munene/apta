
CREATE TYPE public.draft_status AS ENUM (
    'draft',
    'approved',
    'superseded'
);

CREATE TYPE public.job_status AS ENUM (
    'queued',
    'analyzing',
    'in_review',
    'approved',
    'rejected',
    'failed'
);

CREATE TABLE public.jobs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    title character varying(300) NOT NULL,
    company character varying(200) NOT NULL,
    location character varying(200),
    source character varying(50) DEFAULT 'manual'::character varying NOT NULL,
    source_url text,
    description text NOT NULL,
    status public.job_status DEFAULT 'queued'::public.job_status NOT NULL,
    error text,
    fetched_on date DEFAULT CURRENT_DATE NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.master_cvs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    label character varying(120) NOT NULL,
    version integer NOT NULL,
    is_active boolean DEFAULT false NOT NULL,
    data jsonb NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);

CREATE TABLE public.tailored_drafts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    job_id uuid NOT NULL,
    master_cv_id uuid NOT NULL,
    revision integer NOT NULL,
    status public.draft_status DEFAULT 'draft'::public.draft_status NOT NULL,
    model character varying(100) NOT NULL,
    prompt_version character varying(20) NOT NULL,
    ai_output jsonb NOT NULL,
    content jsonb NOT NULL,
    matched_keywords text[] DEFAULT '{}'::text[] NOT NULL,
    missing_keywords text[] DEFAULT '{}'::text[] NOT NULL,
    match_score smallint,
    cover_letter text,
    pdf_path text,
    approved_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT ck_tailored_drafts_match_score_range CHECK (((match_score >= 0) AND (match_score <= 100)))
);

ALTER TABLE ONLY public.jobs
    ADD CONSTRAINT pk_jobs PRIMARY KEY (id);

ALTER TABLE ONLY public.master_cvs
    ADD CONSTRAINT pk_master_cvs PRIMARY KEY (id);

ALTER TABLE ONLY public.tailored_drafts
    ADD CONSTRAINT pk_tailored_drafts PRIMARY KEY (id);

ALTER TABLE ONLY public.jobs
    ADD CONSTRAINT uq_jobs_source_url UNIQUE (source_url);

ALTER TABLE ONLY public.tailored_drafts
    ADD CONSTRAINT uq_tailored_drafts_job_revision UNIQUE (job_id, revision);

CREATE INDEX ix_jobs_fetched_on_status ON public.jobs USING btree (fetched_on, status);

CREATE INDEX ix_master_cvs_data_gin ON public.master_cvs USING gin (data jsonb_path_ops);

CREATE UNIQUE INDEX uq_master_cvs_single_active ON public.master_cvs USING btree (is_active) WHERE is_active;

CREATE UNIQUE INDEX uq_master_cvs_version ON public.master_cvs USING btree (version);

CREATE UNIQUE INDEX uq_tailored_drafts_one_approved ON public.tailored_drafts USING btree (job_id) WHERE (status = 'approved'::public.draft_status);

ALTER TABLE ONLY public.tailored_drafts
    ADD CONSTRAINT fk_tailored_drafts_job_id_jobs FOREIGN KEY (job_id) REFERENCES public.jobs(id) ON DELETE CASCADE;

ALTER TABLE ONLY public.tailored_drafts
    ADD CONSTRAINT fk_tailored_drafts_master_cv_id_master_cvs FOREIGN KEY (master_cv_id) REFERENCES public.master_cvs(id) ON DELETE RESTRICT;

