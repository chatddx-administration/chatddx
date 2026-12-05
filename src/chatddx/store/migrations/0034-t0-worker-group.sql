-- Policy: the group whose view a job was queued in, so that it is sent and scored as that
-- view sees things; none for the person alone.
ALTER TABLE worker.job ADD COLUMN "group" bigint REFERENCES identity.groups;
