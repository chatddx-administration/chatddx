-- Policy: groups are never removed, so that what a view showed can be told again; members
-- come and go.
GRANT SELECT, INSERT, UPDATE ON identity.groups TO chatddx_writer;
GRANT SELECT, INSERT, DELETE ON identity.member TO chatddx_writer;
GRANT SELECT ON identity.groups, identity.member TO chatddx_reader;
