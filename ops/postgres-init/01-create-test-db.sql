-- A second database, for the test suite.
--
-- Tests must not share a database with a running backend: its job workers poll
-- every few seconds, and a worker claiming a row while a test's teardown
-- TRUNCATEs the table produces a failure that looks random and is not. That
-- happened once during Phase 1A, which is why this file exists.
--
-- Run by the postgres image's initdb hook, so it exists before anything
-- connects. Dropping the volume recreates it.
CREATE DATABASE mba_lab_test;
