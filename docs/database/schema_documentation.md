# Database Schema Documentation

**Database:** trigpoin_trigs
**Export Date:** 2025-08-22 00:06:18.288963
**Total Tables:** 38

## Table Overview

- **OSGBIW**: 31,518 rows, 15 columns
- **ad2user**: 0 rows, 4 columns
- **attr**: 14 rows, 12 columns
- **attrset**: 31,518 rows, 5 columns
- **attrset_attrval**: 441,252 rows, 3 columns
- **attrsource**: 2 rows, 6 columns
- **attrval**: 142,930 rows, 8 columns
- **audit**: 1 rows, 16 columns
- **audit_simple**: 0 rows, 4 columns
- **barrytools**: 76 rows, 21 columns
- **cache**: 0 rows, 37 columns
- **coord2county**: 35,247 rows, 4 columns
- **county**: 72 rows, 8 columns
- **nearest**: 72 rows, 8 columns
- **os_net_web**: 844 rows, 2 columns
- **percentile**: 0 rows, 4 columns
- **place**: 39,134 rows, 15 columns
- **postcode6**: 8,481 rows, 10 columns
- **postcode8**: 54,552 rows, 5 columns
- **route_item**: 0 rows, 4 columns
- **server**: 3 rows, 4 columns
- **sms**: 518 rows, 13 columns
- **status**: 7 rows, 4 columns
- **tlog**: 468,414 rows, 15 columns
- **town**: 1,915 rows, 6 columns
- **tphoto**: 402,671 rows, 19 columns
- **tphotoclass**: 5,292 rows, 2 columns
- **tphotostats**: 0 rows, 4 columns
- **tphotovote**: 94,832 rows, 5 columns
- **tquery**: 2,456,719 rows, 13 columns
- **tquizscores**: 3,277 rows, 8 columns
- **trig**: 25,810 rows, 36 columns
- **trigdata**: 7,314 rows, 33 columns
- **trigdatafields**: 32 rows, 10 columns
- **trigstats**: 25,066 rows, 11 columns
- **tuserstats**: 0 rows, 2 columns
- **twatch**: 5 rows, 5 columns
- **user**: 14,682 rows, 55 columns

## Detailed Table Schemas

### OSGBIW

**Rows:** 31,518

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | INTEGER | No |  | ✅ |
| Trig Name | VARCHAR(255) COLLATE "utf8mb3_general_ci" | Yes |  |  |
| Original Name | VARCHAR(255) COLLATE "utf8mb3_general_ci" | Yes |  |  |
| New Name | VARCHAR(255) COLLATE "utf8mb3_general_ci" | Yes |  |  |
| EASTING | DECIMAL(10, 2) | Yes |  |  |
| NORTHING | DECIMAL(10, 2) | Yes |  |  |
| HEIGHT | DECIMAL(9, 3) | Yes |  |  |
| ORDER | INTEGER | Yes |  |  |
| TYPE OF MARK | VARCHAR(255) COLLATE "utf8mb3_general_ci" | Yes |  |  |
| Computing Date | VARCHAR(10) COLLATE "utf8mb3_general_ci" | Yes |  |  |
| CLASS OF LEVELLING | INTEGER | Yes |  |  |
| Date of Levelling | VARCHAR(255) COLLATE "utf8mb3_general_ci" | Yes |  |  |
| LEVELLING DATUM | VARCHAR(255) COLLATE "utf8mb3_general_ci" | Yes |  |  |
| DESTROYED MARK INDICATOR | INTEGER | Yes |  |  |
| COMMENTS | VARCHAR(255) COLLATE "utf8mb3_general_ci" | Yes |  |  |


### ad2user

**Rows:** 0

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| ad_code | CHAR(6) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| user_id | MEDIUMINT | No |  | ✅ |
| eligible_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |
### attr

**Rows:** 14

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | INTEGER | No |  | ✅ |
| attrsource_id | INTEGER | No |  |  |
| name | VARCHAR(45) COLLATE "utf8mb3_general_ci" | No |  |  |
| description | VARCHAR(255) COLLATE "utf8mb3_general_ci" | No |  |  |
| mandatory | TINYINT | No |  |  |
| multivalued | TINYINT | No |  |  |
| grouped | TINYINT | No |  |  |
| sort_order | INTEGER | No |  |  |
| style | VARCHAR(45) COLLATE "utf8mb3_general_ci" | Yes |  |  |
| url_javaclass | VARCHAR(45) COLLATE "utf8mb3_general_ci" | Yes |  |  |
| type | VARCHAR(45) COLLATE "utf8mb3_general_ci" | Yes |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |


### attrset

**Rows:** 31,518

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | INTEGER | No |  | ✅ |
| trig_id | INTEGER | No |  |  |
| attrsource_id | INTEGER | No |  |  |
| sort_order | INTEGER | No |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |


### attrset_attrval

**Rows:** 441,252

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| attrset_id | INTEGER | No |  | ✅ |
| attrval_id | INTEGER | No |  | ✅ |
| upd_timestamp | TIMESTAMP | Yes |  |  |


### attrsource

**Rows:** 2

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | INTEGER | No |  | ✅ |
| name | VARCHAR(50) COLLATE "utf8mb3_general_ci" | No |  |  |
| descr | TEXT COLLATE "utf8mb3_general_ci" | Yes |  |  |
| url | VARCHAR(255) COLLATE "utf8mb3_general_ci" | Yes |  |  |
| sort_order | INTEGER | No |  |  |
| crt_timestamp | TIMESTAMP | Yes |  |  |


### attrval

**Rows:** 142,930

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | INTEGER | No |  | ✅ |
| attr_id | INTEGER | No |  |  |
| value_string | VARCHAR(255) COLLATE "utf8mb3_general_ci" | Yes |  |  |
| value_double | DOUBLE | Yes |  |  |
| value_bool | TINYINT | Yes |  |  |
| value_point | NULL | Yes |  |  |
| group_name | VARCHAR(255) COLLATE "utf8mb3_general_ci" | Yes |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |


### audit

**Rows:** 1

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | INTEGER | No |  | ✅ |
| authid | MEDIUMINT | No |  |  |
| authname | VARCHAR(80) COLLATE "latin1_swedish_ci" | No |  |  |
| authcid | MEDIUMINT | No |  |  |
| http_host | VARCHAR(25) COLLATE "latin1_swedish_ci" | No |  |  |
| request_uri | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| script_name | VARCHAR(80) COLLATE "latin1_swedish_ci" | No |  |  |
| query_string | VARCHAR(80) COLLATE "latin1_swedish_ci" | No |  |  |
| request_method | VARCHAR(5) COLLATE "latin1_swedish_ci" | No |  |  |
| script_filename | VARCHAR(80) COLLATE "latin1_swedish_ci" | No |  |  |
| http_user_agent | VARCHAR(80) COLLATE "latin1_swedish_ci" | No |  |  |
| remote_user | VARCHAR(80) COLLATE "latin1_swedish_ci" | No |  |  |
| remote_addr | VARCHAR(15) COLLATE "latin1_swedish_ci" | No |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |
| date_local | VARCHAR(80) COLLATE "latin1_swedish_ci" | No |  |  |
| date_gmt | VARCHAR(80) COLLATE "latin1_swedish_ci" | No |  |  |


### audit_simple

**Rows:** 0

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| authid | MEDIUMINT | No |  |  |
| script_name | VARCHAR(80) COLLATE "latin1_swedish_ci" | No |  |  |
| remote_addr | VARCHAR(15) COLLATE "latin1_swedish_ci" | No |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |
### barrytools

**Rows:** 76

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | INTEGER | No |  | ✅ |
| name | VARCHAR(64) COLLATE "latin1_swedish_ci" | No |  |  |
| used_by | SET | No |  |  |
| theme | ENUM | No |  |  |
| theme_others | SET | No |  |  |
| type | ENUM | No |  |  |
| status | ENUM | No |  |  |
| linkable_ind | ENUM | No |  |  |
| title | VARCHAR(64) COLLATE "latin1_swedish_ci" | No |  |  |
| short_desc | VARCHAR(64) COLLATE "latin1_swedish_ci" | No |  |  |
| description | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| p_u | ENUM | No |  |  |
| p_by | ENUM | No |  |  |
| p_county | ENUM | No |  |  |
| p_type | ENUM | No |  |  |
| p_size | ENUM | No |  |  |
| p_date | ENUM | No |  |  |
| p_q | ENUM | No |  |  |
| p_others | TEXT COLLATE "latin1_swedish_ci" | No |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |
| crt_timestamp | TIMESTAMP | Yes |  |  |


### cache

**Rows:** 0

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | MEDIUMINT | No |  | ✅ |
| owner_id | MEDIUMINT | Yes |  |  |
| name | VARCHAR(80) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| placed_date | DATE | Yes |  |  |
| type | CHAR(1) COLLATE "latin1_swedish_ci" | Yes |  |  |
| size | CHAR(1) COLLATE "latin1_swedish_ci" | Yes |  |  |
| difficulty | DECIMAL(2, 1) | Yes |  |  |
| terrain | DECIMAL(2, 1) | Yes |  |  |
| waypoint | VARCHAR(8) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| wgs_lat | DECIMAL(9, 6) | Yes |  |  |
| wgs_long | DECIMAL(9, 6) | Yes |  |  |
| osgb_eastings | MEDIUMINT | Yes |  |  |
| osgb_northings | MEDIUMINT | Yes |  |  |
| osgb_gridref | VARCHAR(14) COLLATE "latin1_swedish_ci" | Yes |  |  |
| postcode6 | VARCHAR(6) COLLATE "latin1_swedish_ci" | Yes |  |  |
| county | VARCHAR(20) COLLATE "latin1_swedish_ci" | No |  |  |
| town | VARCHAR(50) COLLATE "latin1_swedish_ci" | No |  |  |
| available_ind | CHAR(1) COLLATE "latin1_swedish_ci" | Yes |  |  |
| archived_ind | CHAR(1) COLLATE "latin1_swedish_ci" | Yes |  |  |
| archived_date | DATE | Yes |  |  |
| country_id | SMALLINT | No |  |  |
| uk_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| short_description | TEXT COLLATE "latin1_swedish_ci" | No |  |  |
| long_description | TEXT COLLATE "latin1_swedish_ci" | No |  |  |
| encoded_hints | TEXT COLLATE "latin1_swedish_ci" | No |  |  |
| guid | VARCHAR(36) COLLATE "latin1_swedish_ci" | No |  |  |
| problem_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |
| process_xml_timestamp | TIMESTAMP | Yes |  |  |
| process_xml_warning | VARCHAR(20) COLLATE "latin1_swedish_ci" | No |  |  |
| process_web_timestamp | TIMESTAMP | Yes |  |  |
| process_web_warning | VARCHAR(20) COLLATE "latin1_swedish_ci" | No |  |  |
| update_xml_timestamp | TIMESTAMP | Yes |  |  |
| update_web_timestamp | TIMESTAMP | Yes |  |  |
| update_xml_auditid | MEDIUMINT | No |  |  |
| changed_timestamp | TIMESTAMP | Yes |  |  |
| crt_timestamp | TIMESTAMP | Yes |  |  |
### coord2county

**Rows:** 35,247

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| osgb_eastings | MEDIUMINT | No |  | ✅ |
| osgb_northings | MEDIUMINT | No |  | ✅ |
| county_id | TINYINT | No |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |


### county

**Rows:** 72

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | TINYINT | No |  | ✅ |
| name | CHAR(50) COLLATE "latin1_swedish_ci" | No |  |  |
| country | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| type | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| pop | INTEGER | No |  |  |
| hectares | INTEGER | No |  |  |
| coast_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| grey | TINYINT | No |  |  |


### nearest

**Rows:** 72

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | MEDIUMINT | No |  | ✅ |
| user_id | MEDIUMINT | No |  |  |
| osgb_eastings | MEDIUMINT | No |  |  |
| osgb_northings | MEDIUMINT | No |  |  |
| osgb_gridref | VARCHAR(14) COLLATE "latin1_swedish_ci" | No |  |  |
| comment | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| url | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |


### os_net_web

**Rows:** 844

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| stn_number | VARCHAR(14) COLLATE "utf8mb3_general_ci" | Yes |  |  |
| os_net_web_id | INTEGER | Yes |  |  |


### percentile

**Rows:** 0

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| type | CHAR(6) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| percent | TINYINT | No |  | ✅ |
| value | DECIMAL(6, 2) | No |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |
### place

**Rows:** 39,134

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| type | CHAR(6) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| name | CHAR(50) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| addr1 | CHAR(50) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| addr2 | CHAR(50) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| addr3 | CHAR(50) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| addr4 | CHAR(50) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| addr5 | CHAR(50) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| addr6 | CHAR(50) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| postcode8 | CHAR(8) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| phone | CHAR(15) COLLATE "latin1_swedish_ci" | No |  |  |
| wgs_lat | DECIMAL(6, 5) | No |  |  |
| wgs_long | DECIMAL(6, 5) | No |  |  |
| osgb_eastings | MEDIUMINT | No |  |  |
| osgb_northings | MEDIUMINT | No |  |  |
| osgb_gridref | CHAR(14) COLLATE "latin1_swedish_ci" | No |  |  |


### postcode6

**Rows:** 8,481

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| code | CHAR(6) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| code4 | CHAR(4) COLLATE "latin1_swedish_ci" | No |  |  |
| wgs_lat | DECIMAL(6, 5) | No |  |  |
| wgs_long | DECIMAL(6, 5) | No |  |  |
| osgb_eastings | MEDIUMINT | No |  |  |
| osgb_northings | MEDIUMINT | No |  |  |
| osgb_gridref | CHAR(14) COLLATE "latin1_swedish_ci" | No |  |  |
| county | CHAR(20) COLLATE "latin1_swedish_ci" | No |  |  |
| town | CHAR(50) COLLATE "latin1_swedish_ci" | No |  |  |
| postal_town | CHAR(50) COLLATE "latin1_swedish_ci" | No |  |  |


### postcode8

**Rows:** 54,552

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| code | CHAR(8) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| osgb_eastings | MEDIUMINT | No |  |  |
| osgb_northings | MEDIUMINT | No |  |  |
| source | CHAR(20) COLLATE "latin1_swedish_ci" | No |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |


### route_item

**Rows:** 0

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| route_id | MEDIUMINT | No |  |  |
| routeitem_id | MEDIUMINT | No |  | ✅ |
| osgb_eastings | MEDIUMINT | No |  |  |
| osgb_northings | MEDIUMINT | No |  |  |
### server

**Rows:** 3

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | MEDIUMINT | No |  | ✅ |
| url | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| path | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| name | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |


### sms

**Rows:** 518

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | MEDIUMINT | No |  | ✅ |
| in_keyword | VARCHAR(20) COLLATE "latin1_swedish_ci" | No |  |  |
| in_message | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| in_sender | VARCHAR(12) COLLATE "latin1_swedish_ci" | No |  |  |
| in_time | VARCHAR(19) COLLATE "latin1_swedish_ci" | No |  |  |
| user_id | MEDIUMINT | No |  |  |
| proc_sql | TEXT COLLATE "latin1_swedish_ci" | No |  |  |
| proc_debug1 | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| proc_debug2 | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| out_message | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| out_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| out_error | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |


### status

**Rows:** 7

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | INTEGER | No |  | ✅ |
| name | CHAR(20) COLLATE "latin1_swedish_ci" | No |  |  |
| descr | VARCHAR(50) COLLATE "latin1_swedish_ci" | No |  |  |
| limit_descr | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |


### tlog

**Rows:** 468,414

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | MEDIUMINT | No |  | ✅ |
| trig_id | MEDIUMINT | No |  |  |
| user_id | MEDIUMINT | No |  |  |
| date | DATE | No |  |  |
| time | TIME | No |  |  |
| osgb_eastings | MEDIUMINT | No |  |  |
| osgb_northings | MEDIUMINT | No |  |  |
| osgb_gridref | VARCHAR(14) COLLATE "latin1_swedish_ci" | No |  |  |
| fb_number | VARCHAR(10) COLLATE "latin1_swedish_ci" | No |  |  |
| condition | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| comment | TEXT COLLATE "latin1_swedish_ci" | No |  |  |
| score | TINYINT | No |  |  |
| ip_addr | VARCHAR(15) COLLATE "latin1_swedish_ci" | No |  |  |
| source | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |


### town

**Rows:** 1,915

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| name | CHAR(25) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| wgs_lat | DECIMAL(6, 5) | No |  |  |
| wgs_long | DECIMAL(6, 5) | No |  |  |
| osgb_eastings | MEDIUMINT | No |  |  |
| osgb_northings | MEDIUMINT | No |  |  |
| osgb_gridref | CHAR(14) COLLATE "latin1_swedish_ci" | No |  |  |


### tphoto

**Rows:** 402,671

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | MEDIUMINT | No |  | ✅ |
| tlog_id | MEDIUMINT | No |  |  |
| server_id | MEDIUMINT | No |  |  |
| type | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| filename | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| filesize | INTEGER | No |  |  |
| height | MEDIUMINT | No |  |  |
| width | MEDIUMINT | No |  |  |
| icon_filename | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| icon_filesize | INTEGER | No |  |  |
| icon_height | MEDIUMINT | No |  |  |
| icon_width | MEDIUMINT | No |  |  |
| name | VARCHAR(80) COLLATE "latin1_swedish_ci" | No |  |  |
| text_desc | TEXT COLLATE "latin1_swedish_ci" | No |  |  |
| ip_addr | VARCHAR(15) COLLATE "latin1_swedish_ci" | No |  |  |
| public_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| deleted_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| source | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| crt_timestamp | TIMESTAMP | Yes |  |  |


### tphotoclass

**Rows:** 5,292

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | MEDIUMINT | No |  | ✅ |
| photo_class | TINYINT | No |  |  |


### tphotostats

**Rows:** 0

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | MEDIUMINT | No |  | ✅ |
| score_mean | DECIMAL(5, 2) | No |  |  |
| score_baysian | DECIMAL(5, 2) | No |  |  |
| logged_count | SMALLINT | No |  |  |
### tphotovote

**Rows:** 94,832

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | MEDIUMINT | No |  | ✅ |
| tphoto_id | MEDIUMINT | No |  |  |
| user_id | MEDIUMINT | No |  |  |
| score | TINYINT | No |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |


### tquery

**Rows:** 2,456,719

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | MEDIUMINT | No |  | ✅ |
| type | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| text | TEXT COLLATE "latin1_swedish_ci" | No |  |  |
| sql_from | TEXT COLLATE "latin1_swedish_ci" | No |  |  |
| sql_where | TEXT COLLATE "latin1_swedish_ci" | No |  |  |
| sql_having | TEXT COLLATE "latin1_swedish_ci" | No |  |  |
| sql_order | TEXT COLLATE "latin1_swedish_ci" | No |  |  |
| osgb_eastings | MEDIUMINT | No |  |  |
| osgb_northings | MEDIUMINT | No |  |  |
| user_id | MEDIUMINT | Yes |  |  |
| system_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |
| crt_timestamp | TIMESTAMP | Yes |  |  |


### tquizscores

**Rows:** 3,277

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | MEDIUMINT | No |  | ✅ |
| trig_id | MEDIUMINT | No |  |  |
| photo_id | MEDIUMINT | No |  |  |
| result | VARCHAR(5) COLLATE "latin1_swedish_ci" | No |  |  |
| correct | ENUM | No |  |  |
| user_id | MEDIUMINT | No |  |  |
| Game | CHAR(2) COLLATE "latin1_swedish_ci" | No |  |  |
| crt_timestamp | TIMESTAMP | Yes |  |  |


### trig

**Rows:** 25,810

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | MEDIUMINT | No |  | ✅ |
| waypoint | VARCHAR(8) COLLATE "latin1_swedish_ci" | No |  |  |
| name | VARCHAR(50) COLLATE "latin1_swedish_ci" | No |  |  |
| status_id | INTEGER | No |  |  |
| user_added | TINYINT | No |  |  |
| current_use | VARCHAR(25) COLLATE "latin1_swedish_ci" | No |  |  |
| historic_use | VARCHAR(30) COLLATE "latin1_swedish_ci" | No |  |  |
| physical_type | VARCHAR(25) COLLATE "latin1_swedish_ci" | No |  |  |
| wgs_lat | DECIMAL(7, 5) | No |  |  |
| wgs_long | DECIMAL(7, 5) | No |  |  |
| wgs_height | MEDIUMINT | No |  |  |
| osgb_eastings | MEDIUMINT | No |  |  |
| osgb_northings | MEDIUMINT | No |  |  |
| osgb_gridref | VARCHAR(14) COLLATE "latin1_swedish_ci" | No |  |  |
| osgb_height | MEDIUMINT | No |  |  |
| fb_number | VARCHAR(10) COLLATE "latin1_swedish_ci" | No |  |  |
| stn_number | VARCHAR(20) COLLATE "latin1_swedish_ci" | No |  |  |
| stn_number_active | VARCHAR(20) COLLATE "latin1_swedish_ci" | Yes |  |  |
| stn_number_passive | VARCHAR(20) COLLATE "latin1_swedish_ci" | Yes |  |  |
| stn_number_osgb36 | VARCHAR(20) COLLATE "latin1_swedish_ci" | Yes |  |  |
| os_net_web_id | INTEGER | Yes |  |  |
| permission_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| condition | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| postcode6 | VARCHAR(6) COLLATE "latin1_swedish_ci" | No |  |  |
| county | VARCHAR(20) COLLATE "latin1_swedish_ci" | No |  |  |
| town | VARCHAR(50) COLLATE "latin1_swedish_ci" | No |  |  |
| needs_attention | TINYINT | No |  |  |
| attention_comment | TEXT COLLATE "latin1_swedish_ci" | No |  |  |
| crt_date | DATE | No |  |  |
| crt_time | TIME | No |  |  |
| crt_user_id | MEDIUMINT | No |  |  |
| crt_ip_addr | VARCHAR(15) COLLATE "latin1_swedish_ci" | No |  |  |
| admin_user_id | MEDIUMINT | Yes |  |  |
| admin_timestamp | TIMESTAMP | Yes |  |  |
| admin_ip_addr | VARCHAR(15) COLLATE "latin1_swedish_ci" | Yes |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |


### trigdata

**Rows:** 7,314

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | INTEGER | No |  | ✅ |
| near1 | INTEGER | No |  |  |
| near2 | INTEGER | No |  |  |
| near3 | INTEGER | No |  |  |
| near4 | INTEGER | No |  |  |
| near5 | INTEGER | No |  |  |
| near10 | INTEGER | No |  |  |
| near15 | INTEGER | No |  |  |
| near20 | INTEGER | No |  |  |
| near100 | INTEGER | No |  |  |
| near1000 | INTEGER | No |  |  |
| mwayjtn | VARCHAR(10) COLLATE "latin1_swedish_ci" | No |  |  |
| mwaydist | INTEGER | No |  |  |
| aroaddist | INTEGER | No |  |  |
| aroade | MEDIUMINT | No |  |  |
| aroadn | MEDIUMINT | No |  |  |
| area_osgb_height | INTEGER | No |  |  |
| osgb_height_dif | INTEGER | No |  |  |
| trackdist | INTEGER | No |  |  |
| tracke | MEDIUMINT | No |  |  |
| trackn | MEDIUMINT | No |  |  |
| broaddist | INTEGER | No |  |  |
| broade | MEDIUMINT | No |  |  |
| broadn | MEDIUMINT | No |  |  |
| croaddist | INTEGER | No |  |  |
| croadn | MEDIUMINT | No |  |  |
| croade | MEDIUMINT | No |  |  |
| countryside | DOUBLE | No |  |  |
| woodland | DOUBLE | No |  |  |
| urban | DOUBLE | No |  |  |
| stndist | INTEGER | No |  |  |
| stne | MEDIUMINT | No |  |  |
| stnn | MEDIUMINT | No |  |  |


### trigdatafields

**Rows:** 32

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| field | VARCHAR(20) COLLATE "latin1_swedish_ci" | No |  | ✅ |
| field_group | VARCHAR(20) COLLATE "latin1_swedish_ci" | No |  |  |
| field_enabled | ENUM | No |  |  |
| multipler | DOUBLE | No |  |  |
| description | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| description_low | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| description_high | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| includes_position | VARCHAR(20) COLLATE "latin1_swedish_ci" | No |  |  |
| data_source | VARCHAR(10) COLLATE "latin1_swedish_ci" | No |  |  |
| explanation | VARCHAR(64) COLLATE "latin1_swedish_ci" | No |  |  |


### trigstats

**Rows:** 25,066

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | MEDIUMINT | No |  | ✅ |
| logged_first | DATE | No |  |  |
| logged_last | DATE | No |  |  |
| logged_count | MEDIUMINT | No |  |  |
| found_last | DATE | No |  |  |
| found_count | MEDIUMINT | No |  |  |
| photo_count | MEDIUMINT | No |  |  |
| score_mean | DECIMAL(5, 2) | No |  |  |
| score_baysian | DECIMAL(5, 2) | No |  |  |
| area_osgb_height | SMALLINT | No |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |


### tuserstats

**Rows:** 0

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| user_id | INTEGER | No |  | ✅ |
| avg_visits | FLOAT | No |  |  |
### twatch

**Rows:** 5

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| user_id | MEDIUMINT | No |  | ✅ |
| trig_id | MEDIUMINT | No |  | ✅ |
| email_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |
| crt_timestamp | TIMESTAMP | Yes |  |  |


### user

**Rows:** 14,682

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | MEDIUMINT | No |  | ✅ |
| cacher_id | MEDIUMINT | No |  |  |
| name | VARCHAR(30) COLLATE "latin1_swedish_ci" | No |  |  |
| firstname | VARCHAR(30) COLLATE "latin1_swedish_ci" | No |  |  |
| surname | VARCHAR(30) COLLATE "latin1_swedish_ci" | No |  |  |
| email | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| email_challenge | VARCHAR(34) COLLATE "latin1_swedish_ci" | No |  |  |
| email_valid | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| email_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| homepage | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| distance_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| about | TEXT COLLATE "latin1_swedish_ci" | No |  |  |
| status_max | INTEGER | No |  |  |
| home1_name | VARCHAR(20) COLLATE "latin1_swedish_ci" | No |  |  |
| home1_eastings | MEDIUMINT | No |  |  |
| home1_northings | MEDIUMINT | No |  |  |
| home1_gridref | VARCHAR(14) COLLATE "latin1_swedish_ci" | No |  |  |
| home2_name | VARCHAR(20) COLLATE "latin1_swedish_ci" | No |  |  |
| home2_eastings | MEDIUMINT | No |  |  |
| home2_northings | MEDIUMINT | No |  |  |
| home2_gridref | VARCHAR(14) COLLATE "latin1_swedish_ci" | No |  |  |
| home3_name | VARCHAR(20) COLLATE "latin1_swedish_ci" | No |  |  |
| home3_eastings | MEDIUMINT | No |  |  |
| home3_northings | MEDIUMINT | No |  |  |
| home3_gridref | VARCHAR(14) COLLATE "latin1_swedish_ci" | No |  |  |
| album_rows | TINYINT | No |  |  |
| album_cols | TINYINT | No |  |  |
| public_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| sms_number | VARCHAR(12) COLLATE "latin1_swedish_ci" | Yes |  |  |
| sms_credit | MEDIUMINT | No |  |  |
| sms_grace | TINYINT | No |  |  |
| cryptpw | VARCHAR(34) COLLATE "latin1_swedish_ci" | No |  |  |
| cacher_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| trigger_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| admin_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| crt_date | DATE | No |  |  |
| crt_time | TIME | No |  |  |
| upd_timestamp | TIMESTAMP | Yes |  |  |
| disclaimer_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| disclaimer_timestamp | TIMESTAMP | Yes |  |  |
| gc_licence_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| gc_licence_timestamp | TIMESTAMP | Yes |  |  |
| gc_auth_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| gc_auth_challenge | VARCHAR(34) COLLATE "latin1_swedish_ci" | No |  |  |
| gc_auth_timestamp | TIMESTAMP | Yes |  |  |
| gc_premium_ind | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| gc_premium_timestamp | TIMESTAMP | Yes |  |  |
| nearest_max_m | INTEGER | No |  |  |
| online_map_type | VARCHAR(10) COLLATE "latin1_swedish_ci" | No |  |  |
| online_map_type2 | VARCHAR(10) COLLATE "latin1_swedish_ci" | No |  |  |
| trigmap_b | TINYINT | No |  |  |
| trigmap_l | TINYINT | No |  |  |
| trigmap_c | TINYINT | No |  |  |
| showscores | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| showhandi | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |

