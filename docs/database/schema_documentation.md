# Database Schema Documentation

**Database:** trigpoin_trigs
**Export Date:** 2025-08-22 00:06:18.288963
**Total Tables:** 21

## Table Overview

- **OSGBIW**: 31,518 rows, 15 columns

- **attr**: 14 rows, 12 columns
- **attrset**: 31,518 rows, 5 columns
- **attrset_attrval**: 441,252 rows, 3 columns
- **attrsource**: 2 rows, 6 columns
- **attrval**: 142,930 rows, 8 columns



- **county**: 72 rows, 8 columns

- **os_net_web**: 844 rows, 2 columns

- **place**: 39,134 rows, 15 columns
- **postcode6**: 8,481 rows, 10 columns
- **postcode8**: 54,552 rows, 5 columns

- **server**: 3 rows, 4 columns

- **status**: 7 rows, 4 columns
- **tlog**: 468,414 rows, 15 columns
- **town**: 1,915 rows, 6 columns
- **tphoto**: 402,671 rows, 19 columns


- **tphotovote**: 94,832 rows, 5 columns
- **tquery**: 2,456,719 rows, 13 columns

- **trig**: 25,810 rows, 36 columns


- **trigstats**: 25,066 rows, 11 columns


- **user**: 14,682 rows, 55 columns

## Detailed Table Schemas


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



### os_net_web

**Rows:** 844

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| stn_number | VARCHAR(14) COLLATE "utf8mb3_general_ci" | Yes |  |  |
| os_net_web_id | INTEGER | Yes |  |  |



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



### server

**Rows:** 3

#### Columns
| Column | Type | Nullable | Default | Primary Key |
|--------|------|----------|---------|-------------|
| id | MEDIUMINT | No |  | ✅ |
| url | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| path | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |
| name | VARCHAR(255) COLLATE "latin1_swedish_ci" | No |  |  |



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
| nearest_max_m | INTEGER | No |  |  |
| online_map_type | VARCHAR(10) COLLATE "latin1_swedish_ci" | No |  |  |
| online_map_type2 | VARCHAR(10) COLLATE "latin1_swedish_ci" | No |  |  |
| trigmap_b | TINYINT | No |  |  |
| trigmap_l | TINYINT | No |  |  |
| trigmap_c | TINYINT | No |  |  |
| showscores | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |
| showhandi | CHAR(1) COLLATE "latin1_swedish_ci" | No |  |  |

