-- List source columns explicitly. A view built on `select *` depends on every
-- column of "user" (Postgres expands * when the view is created), which blocks
-- dropping unrelated columns and pulls personal-data columns into the view.
with source as (
    select
        id,
        name,
        crt_date,
        about,
        upd_timestamp
    from {{ source('trigpointing', 'user') }}
)

select
    id as user_id,
    name as username,
    crt_date as member_since_date,
    about,
    upd_timestamp
from source
