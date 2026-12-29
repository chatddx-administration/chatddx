-- Policy: chatddx_reader gets nothing: the keys are secrets in the clear.
GRANT SELECT, INSERT, DELETE ON identity.own_key TO chatddx_writer;
