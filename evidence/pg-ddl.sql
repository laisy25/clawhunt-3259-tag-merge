--
-- PostgreSQL database dump
--

-- Dumped from database version 16.9
-- Dumped by pg_dump version 16.9

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: activity; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.activity (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    title character varying(200) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by character varying(64) DEFAULT 'system'::character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone
);


--
-- Name: activity_tag; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.activity_tag (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    activity_id uuid NOT NULL,
    tag_id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by character varying(64) DEFAULT 'system'::character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone
);


--
-- Name: alembic_version; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alembic_version (
    version_num character varying(32) NOT NULL
);


--
-- Name: capability_card; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.capability_card (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    title character varying(200) NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by character varying(64) DEFAULT 'system'::character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone
);


--
-- Name: capability_card_tag; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.capability_card_tag (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    card_id uuid NOT NULL,
    tag_id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by character varying(64) DEFAULT 'system'::character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone
);


--
-- Name: domain_event; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.domain_event (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    name character varying(64) NOT NULL,
    aggregate_type character varying(32) NOT NULL,
    aggregate_id uuid NOT NULL,
    payload jsonb DEFAULT '{}'::jsonb NOT NULL,
    occurred_at timestamp with time zone DEFAULT now() NOT NULL,
    published_at timestamp with time zone,
    attempts integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by character varying(64) DEFAULT 'system'::character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone
);


--
-- Name: member_enterprise; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.member_enterprise (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    name character varying(200) NOT NULL,
    industry character varying(64),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by character varying(64) DEFAULT 'system'::character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone
);


--
-- Name: member_enterprise_tag; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.member_enterprise_tag (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    enterprise_id uuid NOT NULL,
    tag_id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by character varying(64) DEFAULT 'system'::character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone
);


--
-- Name: supply_demand_item; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.supply_demand_item (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    title character varying(200) NOT NULL,
    kind character varying(16) DEFAULT 'supply'::character varying NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by character varying(64) DEFAULT 'system'::character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone,
    CONSTRAINT ck_supply_demand_kind CHECK (((kind)::text = ANY ((ARRAY['supply'::character varying, 'demand'::character varying])::text[])))
);


--
-- Name: supply_demand_item_tag; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.supply_demand_item_tag (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    item_id uuid NOT NULL,
    tag_id uuid NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by character varying(64) DEFAULT 'system'::character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone
);


--
-- Name: taxonomy_dictionary; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.taxonomy_dictionary (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    code character varying(64) NOT NULL,
    name character varying(128) NOT NULL,
    description text,
    sort_no integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by character varying(64) DEFAULT 'system'::character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone
);


--
-- Name: taxonomy_tag; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.taxonomy_tag (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    dictionary_id uuid NOT NULL,
    code character varying(64) NOT NULL,
    name character varying(128) NOT NULL,
    description text,
    parent_id uuid,
    status character varying(16) DEFAULT 'active'::character varying NOT NULL,
    merged_into_id uuid,
    merged_at timestamp with time zone,
    merged_by character varying(64),
    aliases text[] DEFAULT '{}'::text[] NOT NULL,
    sort_no integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by character varying(64) DEFAULT 'system'::character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone,
    CONSTRAINT ck_tag_merged_needs_target CHECK ((((status)::text <> 'merged'::text) OR (merged_into_id IS NOT NULL))),
    CONSTRAINT ck_tag_merged_not_self CHECK (((merged_into_id IS NULL) OR (merged_into_id <> id))),
    CONSTRAINT ck_tag_status CHECK (((status)::text = ANY ((ARRAY['active'::character varying, 'merged'::character varying, 'deprecated'::character varying])::text[])))
);


--
-- Name: taxonomy_tag_merge; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.taxonomy_tag_merge (
    id uuid NOT NULL,
    org_id uuid NOT NULL,
    site_id uuid NOT NULL,
    dictionary_id uuid NOT NULL,
    source_tag_id uuid NOT NULL,
    target_tag_id uuid NOT NULL,
    actor character varying(64) DEFAULT 'system'::character varying NOT NULL,
    migrated jsonb DEFAULT '{}'::jsonb NOT NULL,
    deduped jsonb DEFAULT '{}'::jsonb NOT NULL,
    aliases_added text[] DEFAULT '{}'::text[] NOT NULL,
    children_reparented integer DEFAULT 0 NOT NULL,
    event_id uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    created_by character varying(64) DEFAULT 'system'::character varying NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    deleted_at timestamp with time zone
);


--
-- Name: activity activity_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.activity
    ADD CONSTRAINT activity_pkey PRIMARY KEY (id);


--
-- Name: activity_tag activity_tag_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.activity_tag
    ADD CONSTRAINT activity_tag_pkey PRIMARY KEY (id);


--
-- Name: alembic_version alembic_version_pkc; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alembic_version
    ADD CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num);


--
-- Name: capability_card capability_card_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.capability_card
    ADD CONSTRAINT capability_card_pkey PRIMARY KEY (id);


--
-- Name: capability_card_tag capability_card_tag_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.capability_card_tag
    ADD CONSTRAINT capability_card_tag_pkey PRIMARY KEY (id);


--
-- Name: domain_event domain_event_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.domain_event
    ADD CONSTRAINT domain_event_pkey PRIMARY KEY (id);


--
-- Name: member_enterprise member_enterprise_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.member_enterprise
    ADD CONSTRAINT member_enterprise_pkey PRIMARY KEY (id);


--
-- Name: member_enterprise_tag member_enterprise_tag_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.member_enterprise_tag
    ADD CONSTRAINT member_enterprise_tag_pkey PRIMARY KEY (id);


--
-- Name: supply_demand_item supply_demand_item_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.supply_demand_item
    ADD CONSTRAINT supply_demand_item_pkey PRIMARY KEY (id);


--
-- Name: supply_demand_item_tag supply_demand_item_tag_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.supply_demand_item_tag
    ADD CONSTRAINT supply_demand_item_tag_pkey PRIMARY KEY (id);


--
-- Name: taxonomy_dictionary taxonomy_dictionary_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.taxonomy_dictionary
    ADD CONSTRAINT taxonomy_dictionary_pkey PRIMARY KEY (id);


--
-- Name: taxonomy_tag_merge taxonomy_tag_merge_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.taxonomy_tag_merge
    ADD CONSTRAINT taxonomy_tag_merge_pkey PRIMARY KEY (id);


--
-- Name: taxonomy_tag taxonomy_tag_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.taxonomy_tag
    ADD CONSTRAINT taxonomy_tag_pkey PRIMARY KEY (id);


--
-- Name: taxonomy_dictionary uq_dictionary_org_code; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.taxonomy_dictionary
    ADD CONSTRAINT uq_dictionary_org_code UNIQUE (org_id, code);


--
-- Name: taxonomy_tag_merge uq_tag_merge_org_source; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.taxonomy_tag_merge
    ADD CONSTRAINT uq_tag_merge_org_source UNIQUE (org_id, source_tag_id);


--
-- Name: ix_activity_tag_tag; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_activity_tag_tag ON public.activity_tag USING btree (org_id, tag_id) WHERE (deleted_at IS NULL);


--
-- Name: ix_capability_card_tag_tag; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_capability_card_tag_tag ON public.capability_card_tag USING btree (org_id, tag_id) WHERE (deleted_at IS NULL);


--
-- Name: ix_dictionary_org; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_dictionary_org ON public.taxonomy_dictionary USING btree (org_id);


--
-- Name: ix_domain_event_name_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_domain_event_name_at ON public.domain_event USING btree (name, occurred_at);


--
-- Name: ix_domain_event_unpublished; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_domain_event_unpublished ON public.domain_event USING btree (occurred_at) WHERE (published_at IS NULL);


--
-- Name: ix_enterprise_tag_tag; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_enterprise_tag_tag ON public.member_enterprise_tag USING btree (org_id, tag_id) WHERE (deleted_at IS NULL);


--
-- Name: ix_supply_demand_tag_tag; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_supply_demand_tag_tag ON public.supply_demand_item_tag USING btree (org_id, tag_id) WHERE (deleted_at IS NULL);


--
-- Name: ix_tag_aliases; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tag_aliases ON public.taxonomy_tag USING gin (aliases);


--
-- Name: ix_tag_dictionary_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tag_dictionary_status ON public.taxonomy_tag USING btree (org_id, dictionary_id, status);


--
-- Name: ix_tag_merge_target; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tag_merge_target ON public.taxonomy_tag_merge USING btree (org_id, target_tag_id);


--
-- Name: ix_tag_merged_into; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tag_merged_into ON public.taxonomy_tag USING btree (merged_into_id);


--
-- Name: ix_tag_parent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_tag_parent ON public.taxonomy_tag USING btree (org_id, parent_id);


--
-- Name: uq_activity_tag_live; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_activity_tag_live ON public.activity_tag USING btree (org_id, activity_id, tag_id) WHERE (deleted_at IS NULL);


--
-- Name: uq_capability_card_tag_live; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_capability_card_tag_live ON public.capability_card_tag USING btree (org_id, card_id, tag_id) WHERE (deleted_at IS NULL);


--
-- Name: uq_enterprise_tag_live; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_enterprise_tag_live ON public.member_enterprise_tag USING btree (org_id, enterprise_id, tag_id) WHERE (deleted_at IS NULL);


--
-- Name: uq_supply_demand_tag_live; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_supply_demand_tag_live ON public.supply_demand_item_tag USING btree (org_id, item_id, tag_id) WHERE (deleted_at IS NULL);


--
-- Name: uq_tag_dictionary_code_live; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_tag_dictionary_code_live ON public.taxonomy_tag USING btree (org_id, dictionary_id, code) WHERE (deleted_at IS NULL);


--
-- Name: activity_tag fk_activity_tag_object; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.activity_tag
    ADD CONSTRAINT fk_activity_tag_object FOREIGN KEY (activity_id) REFERENCES public.activity(id) ON DELETE CASCADE;


--
-- Name: activity_tag fk_activity_tag_tag; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.activity_tag
    ADD CONSTRAINT fk_activity_tag_tag FOREIGN KEY (tag_id) REFERENCES public.taxonomy_tag(id) ON DELETE CASCADE;


--
-- Name: capability_card_tag fk_capability_card_tag_object; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.capability_card_tag
    ADD CONSTRAINT fk_capability_card_tag_object FOREIGN KEY (card_id) REFERENCES public.capability_card(id) ON DELETE CASCADE;


--
-- Name: capability_card_tag fk_capability_card_tag_tag; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.capability_card_tag
    ADD CONSTRAINT fk_capability_card_tag_tag FOREIGN KEY (tag_id) REFERENCES public.taxonomy_tag(id) ON DELETE CASCADE;


--
-- Name: member_enterprise_tag fk_enterprise_tag_object; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.member_enterprise_tag
    ADD CONSTRAINT fk_enterprise_tag_object FOREIGN KEY (enterprise_id) REFERENCES public.member_enterprise(id) ON DELETE CASCADE;


--
-- Name: member_enterprise_tag fk_enterprise_tag_tag; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.member_enterprise_tag
    ADD CONSTRAINT fk_enterprise_tag_tag FOREIGN KEY (tag_id) REFERENCES public.taxonomy_tag(id) ON DELETE CASCADE;


--
-- Name: taxonomy_tag_merge fk_merge_source; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.taxonomy_tag_merge
    ADD CONSTRAINT fk_merge_source FOREIGN KEY (source_tag_id) REFERENCES public.taxonomy_tag(id) ON DELETE RESTRICT;


--
-- Name: taxonomy_tag_merge fk_merge_target; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.taxonomy_tag_merge
    ADD CONSTRAINT fk_merge_target FOREIGN KEY (target_tag_id) REFERENCES public.taxonomy_tag(id) ON DELETE RESTRICT;


--
-- Name: supply_demand_item_tag fk_supply_demand_tag_object; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.supply_demand_item_tag
    ADD CONSTRAINT fk_supply_demand_tag_object FOREIGN KEY (item_id) REFERENCES public.supply_demand_item(id) ON DELETE CASCADE;


--
-- Name: supply_demand_item_tag fk_supply_demand_tag_tag; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.supply_demand_item_tag
    ADD CONSTRAINT fk_supply_demand_tag_tag FOREIGN KEY (tag_id) REFERENCES public.taxonomy_tag(id) ON DELETE CASCADE;


--
-- Name: taxonomy_tag fk_tag_dictionary; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.taxonomy_tag
    ADD CONSTRAINT fk_tag_dictionary FOREIGN KEY (dictionary_id) REFERENCES public.taxonomy_dictionary(id) ON DELETE RESTRICT;


--
-- Name: taxonomy_tag fk_tag_merged_into; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.taxonomy_tag
    ADD CONSTRAINT fk_tag_merged_into FOREIGN KEY (merged_into_id) REFERENCES public.taxonomy_tag(id) ON DELETE RESTRICT;


--
-- Name: taxonomy_tag fk_tag_parent; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.taxonomy_tag
    ADD CONSTRAINT fk_tag_parent FOREIGN KEY (parent_id) REFERENCES public.taxonomy_tag(id) ON DELETE RESTRICT;


--
-- PostgreSQL database dump complete
--

