-- database/seed.sql
-- Reference data of the Causeway traffic prediction project.
-- It inserts the 4 checkpoints (table locations) and the 6 LTA cameras
-- (table cameras), and nothing else. The rows and the three statements are
-- those of docs/database_design.md, section 9. If a value has to change,
-- that document is changed first.
--
-- STATUS
--   Written without being run. PostgreSQL was not installed when this file
--   was written, so the first run in Phase 2 is its first test.
--
-- WHEN TO RUN IT
--   After the Alembic migration has created the tables
--   (alembic -c backend/alembic.ini upgrade head). The same file is used for
--   the development, the test, the demonstration and the hosted database.
--   On the development PC it is run by the script scripts/db_seed.ps1
--   (see docs/phase2_database_guide.md).
--
-- IDEMPOTENT
--   The file can be run any number of times. The second and every later
--   run changes nothing
--     - each INSERT skips a row whose id already exists (ON CONFLICT DO NOTHING)
--     - the UPDATE only touches rows whose pairing is still NULL
--   The other side of that rule is that a corrected value in this file does
--   NOT reach a database that is already seeded. Correcting a seeded row is
--   a migration (docs/database_design.md, sections 4.2 and 9.3).
--
-- ONE TRANSACTION
--   BEGIN and COMMIT wrap the three statements, so either all of the
--   reference data is written or none of it is.
--
-- EXPLICIT IDS
--   locations.id and cameras.id are plain SMALLINT keys with no sequence, so
--   the ids are written here. Other tables and the tests refer to them.
--
-- RULES FOR EDITING THIS FILE
--   - Plain SQL only, no psql meta-commands (lines that start with a
--     backslash). The tests send the whole file through the database driver
--     in one call, and the driver does not understand them.
--   - Plain ASCII, saved without a byte order mark. Do not recreate the file
--     with a PowerShell redirection, which would save it in another encoding.
--   - The comments deliberately contain no colon, percent sign, semicolon or
--     quotation mark. A program that sends this text through a driver may
--     treat those characters as parameter markers or statement ends.

BEGIN;

-- ---------------------------------------------------------------------
-- 1. locations, the four checkpoints
-- ---------------------------------------------------------------------
-- Sources (the full web addresses are in docs/database_design.md, section 9.1)
--   names of WOODLANDS and TUAS      Immigration and Checkpoints Authority
--                                    of Singapore, page Our Checkpoints
--   names of JB_CIQ and SECOND_LINK  Jabatan Imigresen Malaysia, Johor. The
--                                    part in brackets is a project label that
--                                    follows the wording of the project brief
--                                    and is not part of the official name
--   coordinates                      centre point of each checkpoint building
--                                    outline in OpenStreetMap, read through
--                                    Nominatim and rounded to 4 decimal places
--                                    (about 11 m). Map-pin accuracy, not
--                                    survey accuracy. The two Malaysian points
--                                    rest on volunteer-edited sources only
--                                      WOODLANDS    way 450538612
--                                      TUAS         way 842171838
--                                      JB_CIQ       way 536596463
--                                      SECOND_LINK  relation 3577321
--                                    OpenStreetMap data is (c) OpenStreetMap
--                                    contributors, ODbL licence
--   country_code, crossing,          project design (docs/architecture.md,
--   has_camera_coverage              sections 2 and 6). Only the two Singapore
--                                    checkpoints have cameras
--
-- paired_location_id is left out here on purpose. It points at another row of
-- this same table, so it is filled in by statement 2, once all four rows exist.
INSERT INTO locations
    (id, code, name, country_code, crossing, latitude, longitude, has_camera_coverage)
VALUES
    (1, 'WOODLANDS',   'Woodlands Checkpoint',                        'SG', 'CAUSEWAY',    1.4460, 103.7686, true),
    (2, 'TUAS',        'Tuas Checkpoint',                             'SG', 'SECOND_LINK', 1.3484, 103.6358, true),
    (3, 'JB_CIQ',      'Bangunan Sultan Iskandar (Johor Bahru CIQ)',  'MY', 'CAUSEWAY',    1.4650, 103.7667, false),
    (4, 'SECOND_LINK', 'Kompleks Sultan Abu Bakar (Second Link CIQ)', 'MY', 'SECOND_LINK', 1.3776, 103.5989, false)
ON CONFLICT (id) DO NOTHING;

-- ---------------------------------------------------------------------
-- 2. The pairing, each checkpoint with the one at the other end of its crossing
-- ---------------------------------------------------------------------
-- Source is the project design (docs/architecture.md, sections 2 and 6).
--   WOODLANDS (1) and JB_CIQ (3) are the two ends of the Causeway.
--   TUAS (2) and SECOND_LINK (4) are the two ends of the Second Link.
-- The prediction service reads this to label a Malaysian-side figure as a
-- paired estimate taken from the Singapore checkpoint.
--
-- The last line is what makes a second run change nothing. Only a row whose
-- pairing is still NULL is updated.
UPDATE locations AS l
   SET paired_location_id = p.paired_id
  FROM (VALUES (1, 3), (2, 4), (3, 1), (4, 2)) AS p (id, paired_id)
 WHERE l.id = p.id
   AND l.paired_location_id IS NULL;

-- ---------------------------------------------------------------------
-- 3. cameras, the six LTA traffic cameras at the two Singapore checkpoints
-- ---------------------------------------------------------------------
-- Sources (details in docs/database_design.md, section 9.2)
--   source_camera_id, description   Annex G of the LTA DataMall API User
--                                   Guide, version 6.11 (30 October 2026).
--                                   The id is stored as text. A description is
--                                   the label LTA gives the camera, not a
--                                   statement of traffic direction
--   coordinates of 2701, 2702,      one call to the data.gov.sg traffic-images
--   2704, 4703 and 4712             service on 12 November 2026, read as raw
--                                   JSON and stored unrounded
--   location_id                     camera ids 27xx stand at Woodlands (1)
--                                   and 47xx at Tuas (2)
--
-- CAVEAT FOR CAMERA 4713 (id 6)
--   Camera 4713 was missing from the response the verifier read, so its two
--   coordinates were NOT seen by the verifier. They come from
--   docs/research_notes.md (section 1.3) and an earlier call that cannot be
--   repeated. Before this file is run for the first time against the
--   development database, compare them with a raw API response that contains
--   camera 4713 and correct the line below if they differ. After the first
--   run a correction is a migration, because this file never changes a row
--   that already exists.
--
-- is_active is not listed. The column default (true) applies, so all six
-- cameras are seeded active.
INSERT INTO cameras
    (id, source_camera_id, location_id, description, latitude, longitude)
VALUES
    (1, '2701', 1, 'Woodlands Causeway (Towards Johor)',         1.447023728, 103.7716543),
    (2, '2702', 1, 'Woodlands Checkpoint',                       1.445554109, 103.7683397),
    (3, '2704', 1, 'BKE (Woodlands Checkpoint) - Woodlands F/O', 1.429588536, 103.769311),
    (4, '4703', 2, 'Tuas Second Link',                           1.348697862, 103.6350413),
    (5, '4712', 2, 'AYE(Tuas) - Tuas Ave 8 Exit',                1.341244001, 103.6439134),
    (6, '4713', 2, 'Tuas Checkpoint',                            1.347645829, 103.6366955)
ON CONFLICT (id) DO NOTHING;

COMMIT;
