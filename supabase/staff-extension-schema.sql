-- Keep the scheduling constraint's extension out of the Data API schema.
begin;
create schema if not exists extensions;
alter extension btree_gist set schema extensions;
commit;
