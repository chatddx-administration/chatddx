-- Policy: the key is kept as it is, since it is sent with every request.
CREATE TABLE identity.own_key (
    person bigint NOT NULL REFERENCES identity.person,
    service text NOT NULL,
    key text NOT NULL,
    PRIMARY KEY (person, service)
);
