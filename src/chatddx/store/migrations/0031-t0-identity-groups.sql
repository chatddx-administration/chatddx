-- Accommodating for SQL, where GROUP is a keyword: the table is named in the plural.
CREATE TABLE identity.groups (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL UNIQUE
);

CREATE TABLE identity.member (
    "group" bigint NOT NULL REFERENCES identity.groups,
    person bigint NOT NULL REFERENCES identity.person,
    PRIMARY KEY ("group", person)
);
CREATE INDEX member_person ON identity.member (person);
