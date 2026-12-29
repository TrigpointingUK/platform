/**
 * API client utilities for making requests to the backend.
 *
 * For authenticated requests, there are two approaches:
 *
 * 1. **New approach (recommended)**: Use authenticatedFetch utilities with automatic 401 retry
 *    ```typescript
 *    import { authenticatedGet, authenticatedPost } from './authenticatedFetch';
 *    const data = await authenticatedGet('/v1/endpoint', getAccessTokenSilently);
 *    ```
 *
 * 2. **Legacy approach**: Pass a pre-fetched token
 *    ```typescript
 *    const token = await getAccessTokenSilently();
 *    const data = await apiGet('/v1/endpoint', token);
 *    ```
 *
 * The new approach handles 401 errors by automatically refreshing the token and retrying.
 */

import { authenticatedGet, type GetAccessTokenSilently } from './authenticatedFetch';

// Re-export authenticated fetch utilities for convenience
export {
  authenticatedFetch,
  authenticatedGet,
  authenticatedPost,
  authenticatedPut,
  authenticatedPatch,
  authenticatedDelete,
  AuthenticationError,
  requireAccessToken,
  type GetAccessTokenSilently,
} from './authenticatedFetch';

const API_BASE = import.meta.env.VITE_API_BASE as string;

// Debug logging for API_BASE
if (!API_BASE) {
  console.error('CRITICAL: VITE_API_BASE is not defined!');
} else {
  console.log('API_BASE configured as:', API_BASE);
}

/**
 * Custom error for duplicate log attempts (409 Conflict)
 */
export class DuplicateLogError extends Error {
  existingLogId: number;
  constructor(message: string, existingLogId: number) {
    super(message);
    this.name = "DuplicateLogError";
    this.existingLogId = existingLogId;
  }
}

/**
 * Parse error response and throw appropriate error type
 */
function parseAndThrowError(status: number, text: string, statusText: string): never {
  // Check for 409 Conflict with duplicate log info
  if (status === 409) {
    try {
      const errorData = JSON.parse(text);
      if (errorData.detail?.existing_log_id) {
        throw new DuplicateLogError(
          errorData.detail.message || "Duplicate log exists",
          errorData.detail.existing_log_id
        );
      }
    } catch (e) {
      if (e instanceof DuplicateLogError) throw e;
      // Fall through to generic error
    }
  }
  throw new Error(`HTTP ${status}: ${text || statusText}`);
}

export async function apiGet<T>(url: string, token?: string): Promise<T> {
  const res = await fetch(`${API_BASE}${url}`, {
    method: "GET",
    headers: {
      Accept: "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    // No credentials - using Bearer tokens only
  });
  
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`HTTP ${res.status}: ${text || res.statusText}`);
  }
  
  return res.json() as Promise<T>;
}

export async function apiPost<T>(
  url: string,
  data: unknown,
  token?: string
): Promise<T> {
  const fullUrl = `${API_BASE}${url}`;
  console.log('apiPost called:', { url, fullUrl, API_BASE, hasToken: !!token });
  
  const res = await fetch(fullUrl, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(data),
  });
  
  console.log('apiPost response:', { url, status: res.status, ok: res.ok });
  
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    console.error('apiPost error:', `HTTP ${res.status}: ${text || res.statusText}`);
    parseAndThrowError(res.status, text, res.statusText);
  }
  
  const jsonResponse = await res.json() as Promise<T>;
  console.log('apiPost success:', { url, response: jsonResponse });
  return jsonResponse;
}

export async function apiPatch<T>(
  url: string,
  data: unknown,
  token?: string
): Promise<T> {
  const res = await fetch(`${API_BASE}${url}`, {
    method: "PATCH",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify(data),
  });
  
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    parseAndThrowError(res.status, text, res.statusText);
  }
  
  return res.json() as Promise<T>;
}

export async function apiDelete<T>(
  url: string,
  token?: string
): Promise<T> {
  const res = await fetch(`${API_BASE}${url}`, {
    method: "DELETE",
    headers: {
      Accept: "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  });
  
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`HTTP ${res.status}: ${text || res.statusText}`);
  }
  
  return res.json() as Promise<T>;
}

export interface RotatePhotoRequest {
  angle: number;
}

export interface Photo {
  id: number;
  log_id: number;
  user_id: number;
  icon_url: string;
  photo_url: string;
  caption: string;
  type: string;
  filesize: number;
  height: number;
  width: number;
  icon_filesize: number;
  icon_height: number;
  icon_width: number;
  text_desc: string;
  license: string;
  user_name?: string;
  trig_id?: number;
  trig_name?: string;
  log_date?: string;
  average_score?: number | null;
  vote_count?: number;
}

/**
 * Rotate a photo by a given angle (90, 180, or 270 degrees)
 */
export async function rotatePhoto(
  photoId: number,
  angle: number,
  token?: string
): Promise<Photo> {
  return apiPost<Photo>(`/v1/photos/${photoId}/rotate`, { angle }, token);
}

/**
 * Upload a photo for a log
 */
export async function uploadPhoto(
  logId: number,
  file: File,
  caption: string,
  text_desc: string,
  type: string,
  license: string,
  token: string
): Promise<Photo> {
  const apiBase = import.meta.env.VITE_API_BASE as string;
  const formData = new FormData();
  formData.append("file", file);
  formData.append("caption", caption);
  formData.append("text_desc", text_desc);
  formData.append("type", type);
  formData.append("license", license);

  const response = await fetch(`${apiBase}/v1/photos?log_id=${logId}`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
    },
    body: formData,
  });

  if (!response.ok) {
    const text = await response.text().catch(() => "");
    throw new Error(`HTTP ${response.status}: ${text || response.statusText}`);
  }

  return response.json() as Promise<Photo>;
}

/**
 * Update photo metadata
 */
export async function updatePhoto(
  photoId: number,
  updates: {
    caption?: string;
    text_desc?: string;
    type?: string;
    license?: string;
  },
  token: string
): Promise<Photo> {
  return apiPatch<Photo>(`/v1/photos/${photoId}`, updates, token);
}

/**
 * Delete a photo (soft delete)
 */
export async function deletePhoto(
  photoId: number,
  token: string
): Promise<void> {
  const apiBase = import.meta.env.VITE_API_BASE as string;
  const response = await fetch(`${apiBase}/v1/photos/${photoId}`, {
    method: "DELETE",
    headers: {
      Authorization: `Bearer ${token}`,
    },
  });

  if (!response.ok) {
    const text = await response.text().catch(() => "");
    throw new Error(`HTTP ${response.status}: ${text || response.statusText}`);
  }
}

/**
 * Get photos for a log
 */
/**
 * Fetch the photos on one of the signed-in member's logs, for the log form.
 *
 * Sends the member's token because the log may still be a draft: the API
 * shows a draft's photos only to its owner, and only on this uncached route
 * (the public /v1/photos listing leaves draft photos out).
 */
export async function getLogPhotos(
  logId: number,
  getAccessTokenSilently: GetAccessTokenSilently
): Promise<Photo[]> {
  const apiBase = import.meta.env.VITE_API_BASE as string;
  const data = await authenticatedGet<{ items?: Photo[] }>(
    `${apiBase}/v1/logs/${logId}/photos?limit=100`,
    getAccessTokenSilently
  );
  return data.items || [];
}

export interface AttrSourceInfo {
  id: number;
  name: string;
  url?: string;
}

export interface AttrSetData {
  values: Record<number, string>;
}

export interface TrigAttrsData {
  source: AttrSourceInfo;
  attr_names: Record<number, string>;
  attribute_sets: AttrSetData[];
}

export interface TrigDetails {
  current_use: string;
  historic_use: string;
  wgs_height: number | null;
  osgb_eastings: number | null;
  osgb_northings: number | null;
  osgb_height: number | null;
  postcode: string;
  county: string;
  town: string;
  fb_number: string;
  stn_number: string;
  stn_number_active?: string;
  legal_message?: string | null;
  stn_number_passive?: string;
  stn_number_osgb36?: string;
  /** Original OS WGS84 latitude */
  original_wgs_lat?: number | null;
  /** Original OS WGS84 longitude */
  original_wgs_long?: number | null;
  /** Original OS grid eastings */
  original_osgb_eastings?: number | null;
  /** Original OS grid northings */
  original_osgb_northings?: number | null;
  /** Original OS grid reference */
  original_osgb_gridref?: string | null;
  /** Grid system for original location: 'gb' or 'ie' */
  original_grid_system?: string | null;
  /** Notes for data cleansing tracking */
  original_provenance?: string | null;
  /** Original OS WGS84 height in metres */
  original_wgs_height?: number | null;
  /** Original OS OSGB height in metres */
  original_osgb_height?: number | null;
}

export interface TrigStats {
  logged_first: string | null;
  logged_last: string | null;
  logged_count: number;
  found_last: string | null;
  found_count: number;
  photo_count: number;
  score_mean: string;
  score_baysian: string;
}

export interface Trig {
  id: number;
  waypoint: string;
  name: string;
  status_name?: string;
  condition: string;
  /** WGS84 latitude (serialized as float, rounded to 5dp) */
  wgs_lat: number;
  /** WGS84 longitude (serialized as float, rounded to 5dp) */
  wgs_long: number;
  osgb_gridref: string;
  /** Grid system: 'gb' (British National Grid) or 'ie' (Irish Grid) */
  grid_system?: 'gb' | 'ie';
  /** Country name (e.g., 'England', 'Ireland', 'Northern Ireland') */
  country_name?: string;
  /** Type code (e.g., HOTINE, FBM) */
  type_code?: string;
  /** Type display name (e.g., Hotine Pillar, Flush Bracket Mark) */
  type_name?: string;
  /** Wiki URL for this type (use for linking to wiki) */
  type_wiki_url?: string;
  /** Category code (e.g., PILLAR, FBM, SURVEY_MARK) */
  category_code?: string;
  /** Category display name (e.g., Pillar, FBM, Survey mark) */
  category_name?: string;
  /** Variant code qualifying the type, e.g. CONCRETE_RING */
  variant_code?: string | null;
  /** Variant display name, e.g. "Concrete ring" */
  variant_name?: string | null;
  /** Variant group display name, e.g. "Detector material" */
  variant_group_name?: string | null;
  details?: TrigDetails;
  stats?: TrigStats;
  attrs?: TrigAttrsData[];
}

export interface Log {
  id: number;
  trig_id: number;
  user_id: number;
  trig_name?: string;
  user_name?: string;
  trig_lat?: number;
  trig_lon?: number;
  trig_condition?: string;
  date: string;
  time: string;
  osgb_eastings: number;
  osgb_northings: number;
  osgb_gridref: string;
  fb_number: string;
  condition: string;
  comment: string;
  score: number;
  source: string;
  // Status: 'P' = Published (default), 'D' = Draft
  status?: string;
  location_distance_m?: number;
  photos?: Photo[];
}

export interface LogCreateInput {
  date: string;
  time: string;
  osgb_eastings: number;
  osgb_northings: number;
  osgb_gridref: string;
  fb_number?: string;
  condition: string;
  comment?: string;
  score: number;
  source?: string;
}

export interface LogUpdateInput {
  date?: string;
  time?: string;
  osgb_eastings?: number;
  osgb_northings?: number;
  osgb_gridref?: string;
  fb_number?: string;
  condition?: string;
  comment?: string;
  score?: number;
  source?: string;
}

/**
 * Create a new log for a trigpoint
 */
export async function createLog(
  trigId: number,
  data: LogCreateInput,
  token: string
): Promise<Log> {
  return apiPost<Log>(`/v1/logs?trig_id=${trigId}`, data, token);
}

/**
 * Update an existing log
 */
export async function updateLog(
  logId: number,
  data: LogUpdateInput,
  token: string
): Promise<Log> {
  return apiPatch<Log>(`/v1/logs/${logId}`, data, token);
}

/**
 * Delete a log (hard delete - also soft-deletes associated photos)
 */
export async function deleteLog(
  logId: number,
  token: string
): Promise<void> {
  const apiBase = import.meta.env.VITE_API_BASE as string;
  const response = await fetch(`${apiBase}/v1/logs/${logId}`, {
    method: "DELETE",
    headers: {
      Authorization: `Bearer ${token}`,
    },
  });

  if (!response.ok) {
    const text = await response.text().catch(() => "");
    throw new Error(`HTTP ${response.status}: ${text || response.statusText}`);
  }
}

export interface ContactRequest {
  name: string;
  email: string;
  subject: string;
  message: string;
  user_id?: number;
  auth0_user_id?: string;
  username?: string;
}

export interface ContactResponse {
  success: boolean;
  message: string;
}

/**
 * Submit contact form
 */
export async function submitContact(
  data: ContactRequest,
  token?: string
): Promise<ContactResponse> {
  return apiPost<ContactResponse>(`/v1/admin/contact`, data, token);
}

export interface AdminUserSearchResult {
  id: number;
  name: string;
  email: string;
  email_valid: string;
  auth0_user_id?: string | null;
  has_auth0_account: boolean;
}

export interface AdminUserSearchResponse {
  items: AdminUserSearchResult[];
}

export async function searchLegacyUsers(
  query: string,
  token: string
): Promise<AdminUserSearchResponse> {
  return apiGet<AdminUserSearchResponse>(
    `/v1/admin/legacy-migration/users?q=${encodeURIComponent(query)}&limit=250`,
    token
  );
}

export interface AdminMigrationRequest {
  user_id: number;
  email: string;
}

export interface AdminMigrationResponse {
  user_id: number;
  username: string;
  email: string;
  auth0_user_id: string;
  message: string;
  /** Anything the admin still needs to do by hand, e.g. delete an orphaned Auth0 account. */
  warning?: string | null;
}

export async function migrateLegacyUser(
  payload: AdminMigrationRequest,
  token: string
): Promise<AdminMigrationResponse> {
  return apiPost<AdminMigrationResponse>(
    `/v1/admin/legacy-migration/migrate`,
    payload,
    token
  );
}

export interface AdminReissueEmailRequest {
  user_id: number;
  email: string;
}

export async function reissueLegacyUserEmail(
  payload: AdminReissueEmailRequest,
  token: string
): Promise<AdminMigrationResponse> {
  return apiPost<AdminMigrationResponse>(
    `/v1/admin/legacy-migration/reissue-email`,
    payload,
    token
  );
}

export type AccountDeletionMode =
  | "anonymise_keep_photos"
  | "anonymise_delete_photos"
  | "purge_all";

export interface AccountDeletionSummary {
  user_id: number;
  username: string;
  full_name: string;
  email: string;
  log_count: number;
  photo_count: number;
}

export interface AccountDeletionEmailBackupResponse {
  success: boolean;
  message: string;
}

export interface AccountDeletionExecuteResponse {
  success: boolean;
  mode: AccountDeletionMode;
  user_id: number;
  previous_username: string;
  new_username?: string | null;
  logs_anonymised: number;
  photos_deleted: number;
  logs_deleted: number;
  s3_photo_delete_failures: number;
  user_row_deleted: boolean;
}

export async function fetchAccountDeletionSummaryMe(
  token: string
): Promise<AccountDeletionSummary> {
  return apiGet<AccountDeletionSummary>(
    "/v1/users/me/account-deletion/summary",
    token
  );
}

export async function postAccountDeletionEmailBackupMe(
  token: string
): Promise<AccountDeletionEmailBackupResponse> {
  return apiPost<AccountDeletionEmailBackupResponse>(
    "/v1/users/me/account-deletion/email-backup",
    {},
    token
  );
}

export async function executeAccountDeletionMe(
  payload: { mode: AccountDeletionMode; feedback?: string | null },
  token: string
): Promise<AccountDeletionExecuteResponse> {
  return apiPost<AccountDeletionExecuteResponse>(
    "/v1/users/me/account-deletion",
    payload,
    token
  );
}

export async function fetchAdminAccountDeletionSummary(
  userId: number,
  token: string
): Promise<AccountDeletionSummary> {
  return apiGet<AccountDeletionSummary>(
    `/v1/admin/users/${userId}/account-deletion/summary`,
    token
  );
}

export async function postAdminAccountDeletionEmailBackup(
  userId: number,
  token: string
): Promise<AccountDeletionEmailBackupResponse> {
  return apiPost<AccountDeletionEmailBackupResponse>(
    `/v1/admin/users/${userId}/account-deletion/email-backup`,
    {},
    token
  );
}

export async function executeAdminAccountDeletion(
  userId: number,
  payload: { mode: AccountDeletionMode; feedback?: string | null },
  token: string
): Promise<AccountDeletionExecuteResponse> {
  return apiPost<AccountDeletionExecuteResponse>(
    `/v1/admin/users/${userId}/account-deletion`,
    payload,
    token
  );
}

// Admin Trigpoint Management Types and Functions

export interface TrigNeedsAttentionSummary {
  count: number;
  latest_update?: string;
}

export interface TrigNeedsAttentionListItem {
  id: number;
  waypoint: string;
  name: string;
  condition: string;
  needs_attention: number;
  attention_comment: string;
  upd_timestamp?: string;
}

export interface TrigNeedsAttentionListResponse {
  items: TrigNeedsAttentionListItem[];
  pagination: {
    total: number;
    limit: number;
    offset: number;
    has_more: boolean;
  };
}

export interface TrigAdminDetail {
  id: number;
  waypoint: string;
  name: string;
  fb_number: string;
  stn_number: string;
  stn_number_active: string;
  stn_number_passive: string;
  stn_number_osgb36: string;
  status_id: number;
  type_id: number | null;
  /** Variant code; null = not recorded */
  variant_code: string | null;
  current_use: string;
  historic_use: string;
  condition: string;
  /** WGS84 latitude (8dp precision, ~1mm) */
  wgs_lat: number;
  /** WGS84 longitude (8dp precision, ~1mm) */
  wgs_long: number;
  /** WGS84 height in metres (4dp precision, 0.1mm) */
  wgs_height: number | null;
  /** OSGB eastings in metres (4dp precision, 0.1mm) */
  osgb_eastings: number;
  /** OSGB northings in metres (4dp precision, 0.1mm) */
  osgb_northings: number;
  osgb_gridref: string;
  /** OSGB height in metres (4dp precision, 0.1mm) */
  osgb_height: number | null;
  /** Grid system: 'gb' (OSGB36) or 'ie' (Irish Grid) */
  grid_system?: 'gb' | 'ie';
  /** Country name (e.g., 'England', 'Ireland') */
  country_name?: string;
  postcode: string;
  county: string;
  town: string;
  needs_attention: number;
  attention_comment: string;
  upd_timestamp?: string;
  legal_message: string | null;
  /** Original OS WGS84 latitude */
  original_wgs_lat: number | null;
  /** Original OS WGS84 longitude */
  original_wgs_long: number | null;
  /** Original OS grid eastings */
  original_osgb_eastings: number | null;
  /** Original OS grid northings */
  original_osgb_northings: number | null;
  /** Original OS grid reference */
  original_osgb_gridref: string | null;
  /** Grid system for original location: 'gb' or 'ie' */
  original_grid_system: string | null;
  /** Notes for data cleansing tracking */
  original_provenance: string | null;
  /** Original OS WGS84 height in metres */
  original_wgs_height: number | null;
  /** Original OS OSGB height in metres */
  original_osgb_height: number | null;
}

export interface TrigAdminUpdate {
  name: string;
  fb_number: string;
  stn_number: string;
  stn_number_active: string;
  stn_number_passive: string;
  stn_number_osgb36: string;
  status_id: number;
  type_id: number | null;
  /** Variant code; null = not recorded */
  variant_code: string | null;
  current_use: string;
  historic_use: string;
  condition: string;
  /** WGS84 latitude (8dp precision, ~1mm) */
  wgs_lat: number | string;
  /** WGS84 longitude (8dp precision, ~1mm) */
  wgs_long: number | string;
  /** WGS84 height in metres (4dp precision, 0.1mm) */
  wgs_height: number | null;
  /** OSGB eastings in metres (4dp precision, 0.1mm) */
  osgb_eastings: number | string;
  /** OSGB northings in metres (4dp precision, 0.1mm) */
  osgb_northings: number | string;
  osgb_gridref: string;
  /** OSGB height in metres (4dp precision, 0.1mm) */
  osgb_height: number | null;
  legal_message: string | null;
  action: "solved" | "revisit" | "cant_fix";
  admin_comment: string;
}

export interface TrigAdminCreate {
  name: string;
  fb_number: string;
  stn_number: string;
  stn_number_active: string;
  stn_number_passive: string;
  stn_number_osgb36: string;
  status_id: number;
  type_id: number | null;
  /** Variant code; null = not recorded */
  variant_code: string | null;
  current_use: string;
  historic_use: string;
  condition: string;
  /** WGS84 latitude (8dp precision, ~1mm) */
  wgs_lat: number | string;
  /** WGS84 longitude (8dp precision, ~1mm) */
  wgs_long: number | string;
  /** WGS84 height in metres (4dp precision, 0.1mm) */
  wgs_height: number | null;
  /** OSGB eastings in metres (4dp precision, 0.1mm) */
  osgb_eastings: number | string;
  /** OSGB northings in metres (4dp precision, 0.1mm) */
  osgb_northings: number | string;
  osgb_gridref: string;
  /** OSGB height in metres (4dp precision, 0.1mm) */
  osgb_height: number | null;
  legal_message: string | null;
  admin_comment: string;
}

export interface StatusRecord {
  id: number;
  name: string;
  descr: string;
  limit_descr: string;
}

/**
 * Get summary of trigpoints needing attention
 */
export async function fetchNeedsAttentionSummary(
  token: string
): Promise<TrigNeedsAttentionSummary> {
  return apiGet<TrigNeedsAttentionSummary>(
    `/v1/admin/trigs/needs-attention/summary`,
    token
  );
}

/**
 * Get paginated list of trigpoints needing attention
 */
export async function fetchNeedsAttentionTrigs(
  params: { skip?: number; limit?: number },
  token: string
): Promise<TrigNeedsAttentionListResponse> {
  const skip = params.skip ?? 0;
  const limit = params.limit ?? 20;
  return apiGet<TrigNeedsAttentionListResponse>(
    `/v1/admin/trigs/needs-attention?skip=${skip}&limit=${limit}`,
    token
  );
}

/**
 * Get trigpoint details for admin editing
 */
export async function fetchTrigForEdit(
  trigId: number,
  token: string
): Promise<TrigAdminDetail> {
  return apiGet<TrigAdminDetail>(`/v1/admin/trigs/${trigId}`, token);
}

/**
 * Update trigpoint with admin privileges
 */
export async function updateTrigAdmin(
  trigId: number,
  data: TrigAdminUpdate,
  token: string
): Promise<TrigAdminDetail> {
  return apiPatch<TrigAdminDetail>(`/v1/admin/trigs/${trigId}`, data, token);
}

/**
 * Create a new trigpoint with admin privileges
 */
export async function createTrigAdmin(
  data: TrigAdminCreate,
  token: string
): Promise<TrigAdminDetail> {
  return apiPost<TrigAdminDetail>(`/v1/admin/trigs`, data, token);
}

/**
 * Move a trigpoint's location to match a log's location (admin only)
 * Sets condition to 'M' and updates wgs_*, osgb_*, and location fields
 */
export async function moveTrigToLogLocation(
  trigId: number,
  logId: number,
  token: string
): Promise<TrigAdminDetail> {
  return apiPost<TrigAdminDetail>(
    `/v1/admin/trigs/${trigId}/move-to-log/${logId}`,
    {},
    token
  );
}

/**
 * Set a trigpoint's condition to match a log's condition (admin only)
 */
export async function setTrigConditionFromLog(
  trigId: number,
  logId: number,
  token: string
): Promise<TrigAdminDetail> {
  return apiPost<TrigAdminDetail>(
    `/v1/admin/trigs/${trigId}/set-condition-from-log/${logId}`,
    {},
    token
  );
}

/**
 * Get all status records for dropdowns
 */
export async function fetchStatuses(token: string): Promise<StatusRecord[]> {
  return apiGet<StatusRecord[]>(`/v1/admin/statuses`, token);
}

// Merge Users Types and Functions

export interface AdminMergeUsersRequest {
  target_user_id: number;
  source_user_id: number;
  dry_run: boolean;
}

export interface MergeRecordCounts {
  tlog: number;
  tphoto: number;
  tphotovote: number;
}

export interface AdminMergeUsersPreview {
  dry_run: true;
  target_user: Record<string, string | number | null | undefined>;
  source_user: Record<string, string | number | null | undefined>;
  estimated_records: MergeRecordCounts;
  profile_updates: Record<string, string | null>;
  auth0_will_update: boolean;
  member_since: string;
}

export interface AdminMergeUsersResponse {
  success: boolean;
  target_user_id: number;
  source_user_id: number;
  updated_records: MergeRecordCounts;
  profile_updated: boolean;
  auth0_updated: boolean;
}

/**
 * Merge source user into target user (admin only)
 */
export async function mergeUsers(
  payload: AdminMergeUsersRequest,
  token: string
): Promise<AdminMergeUsersPreview | AdminMergeUsersResponse> {
  return apiPost<AdminMergeUsersPreview | AdminMergeUsersResponse>(
    `/v1/admin/merge-users`,
    payload,
    token
  );
}

// Logs Needing Attention Types and Functions

export interface LogNeedsAttentionSummary {
  orphaned_count: number;
  duplicate_count: number;
}

export interface OrphanedLogItem {
  id: number;
  trig_id: number | null;
  user_id: number | null;
  user_name: string | null;
  date: string | null;
  time: string | null;
  condition: string | null;
  comment: string | null;
  score: number | null;
  issue_type: "orphaned";
}

export interface DuplicateLogItem {
  trig_id: number | null;
  trig_name: string | null;
  trig_waypoint: string | null;
  user_id: number | null;
  user_name: string | null;
  date: string | null;
  duplicate_count: number;
  logs: DuplicateLogGroupEntry[];
  issue_type: "duplicate";
}

export interface DuplicateLogGroupEntry {
  id: number;
  time: string | null;
  condition: string | null;
  comment: string | null;
  score: number | null;
}

export type LogNeedsAttentionItem = OrphanedLogItem | DuplicateLogItem;

export interface LogNeedsAttentionListResponse {
  items: LogNeedsAttentionItem[];
  pagination: {
    total: number;
    limit: number;
    offset: number;
    has_more: boolean;
  };
}

/**
 * Get summary of logs needing attention (admin only)
 */
export async function fetchLogsNeedsAttentionSummary(
  token: string
): Promise<LogNeedsAttentionSummary> {
  return apiGet<LogNeedsAttentionSummary>(
    `/v1/admin/logs/needs-attention/summary`,
    token
  );
}

/**
 * Get paginated list of logs needing attention (admin only)
 */
export async function fetchLogsNeedsAttention(
  params: { skip?: number; limit?: number },
  token: string
): Promise<LogNeedsAttentionListResponse> {
  const skip = params.skip ?? 0;
  const limit = params.limit ?? 50;
  return apiGet<LogNeedsAttentionListResponse>(
    `/v1/admin/logs/needs-attention?skip=${skip}&limit=${limit}`,
    token
  );
}

/**
 * Delete an orphaned log (admin only)
 */
export async function deleteOrphanedLog(
  logId: number,
  token: string
): Promise<{ success: boolean; message: string }> {
  return apiDelete<{ success: boolean; message: string }>(
    `/v1/admin/logs/${logId}/orphaned`,
    token
  );
}

/**
 * Delete a duplicate log (admin only)
 */
export async function deleteDuplicateLog(
  logId: number,
  token: string
): Promise<{ success: boolean; message: string }> {
  return apiDelete<{ success: boolean; message: string }>(
    `/v1/admin/logs/${logId}/duplicate`,
    token
  );
}

// ============================================================================
// Coordinate Conversion
// ============================================================================

/**
 * Request parameters for coordinate conversion.
 */
export interface CoordinateConversionRequest {
  from: "wgs84" | "osgb" | "irish";
  to: "wgs84" | "osgb" | "irish" | "grid";  // "grid" = auto-detect based on location
  lat?: number;
  lon?: number;
  e?: number;
  n?: number;
  height?: number;
}

/**
 * Input coordinates in the conversion response.
 */
export interface CoordinateInput {
  lat?: number;
  lon?: number;
  e?: number;
  n?: number;
  height?: number;
  gridref?: string;
}

/**
 * Output coordinates in the conversion response.
 */
export interface CoordinateOutput {
  lat?: number;
  lon?: number;
  e?: number;
  n?: number;
  height?: number;
  gridref?: string;
}

/**
 * Response from the coordinate conversion endpoint.
 */
export interface CoordinateConversionResponse {
  from_crs: string;
  to_crs: string;
  input: CoordinateInput;
  output: CoordinateOutput;
  /** Grid system used: 'gb' (OSGB36) or 'ie' (Irish Grid) */
  grid_system?: 'gb' | 'ie';
  /** Country name if auto-detected (e.g., 'Ireland', 'England') */
  country_name?: string;
}

/**
 * Convert coordinates between WGS84 and OSGB36 using OSTN15/OSGM15.
 *
 * This endpoint is public (no authentication required).
 *
 * @example
 * // WGS84 to OSGB (2D)
 * const result = await convertCoordinates({
 *   from: "wgs84",
 *   to: "osgb",
 *   lat: 51.5074,
 *   lon: -0.1276,
 * });
 *
 * @example
 * // WGS84 to OSGB (3D with height)
 * const result = await convertCoordinates({
 *   from: "wgs84",
 *   to: "osgb",
 *   lat: 51.5074,
 *   lon: -0.1276,
 *   height: 100, // ellipsoidal height
 * });
 *
 * @example
 * // OSGB to WGS84
 * const result = await convertCoordinates({
 *   from: "osgb",
 *   to: "wgs84",
 *   e: 530034,
 *   n: 179382,
 * });
 */
export async function convertCoordinates(
  params: CoordinateConversionRequest
): Promise<CoordinateConversionResponse> {
  const searchParams = new URLSearchParams();
  searchParams.set("from", params.from);
  searchParams.set("to", params.to);

  if (params.lat !== undefined) {
    searchParams.set("lat", params.lat.toString());
  }
  if (params.lon !== undefined) {
    searchParams.set("lon", params.lon.toString());
  }
  if (params.e !== undefined) {
    searchParams.set("e", params.e.toString());
  }
  if (params.n !== undefined) {
    searchParams.set("n", params.n.toString());
  }
  if (params.height !== undefined) {
    searchParams.set("height", params.height.toString());
  }

  return apiGet<CoordinateConversionResponse>(
    `/v1/coordinates/convert?${searchParams.toString()}`
  );
}


// ============================================================================
// Types Admin API
// ============================================================================

/**
 * Trig type within a category
 */
export interface TrigType {
  id: number;
  category_id: number;
  code: string;
  name: string;
  description: string | null;
  wiki_url: string | null;
  sort_order: number;
  /** Variant group trigs of this type may choose from, e.g. DETECTOR */
  variant_group?: string | null;
}

/**
 * Trig type with nested category
 */
export interface TrigTypeWithCategory extends TrigType {
  category: TrigCategory;
}

/**
 * Trig category (high-level grouping)
 */
export interface TrigCategory {
  id: number;
  code: string;
  name: string;
  description: string | null;
  wiki_url: string | null;
  sort_order: number;
}

/**
 * Trig category with nested types
 */
export interface TrigCategoryWithTypes extends TrigCategory {
  types: TrigType[];
}

/**
 * Input for creating a new category
 */
export interface TrigCategoryCreateInput {
  code: string;
  name: string;
  description?: string | null;
  wiki_url?: string | null;
  sort_order?: number | null;
}

/**
 * Input for updating a category
 */
export interface TrigCategoryUpdateInput {
  code?: string;
  name?: string;
  description?: string | null;
  wiki_url?: string | null;
  sort_order?: number;
}

/**
 * Input for creating a new type
 */
export interface TrigTypeCreateInput {
  category_id: number;
  code: string;
  name: string;
  description?: string | null;
  wiki_url?: string | null;
  sort_order?: number | null;
  legacy_physical_type?: string | null;
  variant_group?: string | null;
}

/**
 * Input for updating a type
 */
export interface TrigTypeUpdateInput {
  category_id?: number;
  code?: string;
  name?: string;
  description?: string | null;
  wiki_url?: string | null;
  sort_order?: number;
  legacy_physical_type?: string | null;
  variant_group?: string | null;
}

/**
 * Type usage information
 */
export interface TrigTypeUsage {
  type_id: number;
  type_code: string;
  type_name: string;
  usage_count: number;
}

/**
 * Get all categories with their types (admin)
 */
export async function fetchCategoriesWithTypes(
  token: string
): Promise<TrigCategoryWithTypes[]> {
  return apiGet<TrigCategoryWithTypes[]>(`/v1/admin/types/categories`, token);
}

/**
 * Create a new category (admin)
 */
export async function createCategory(
  data: TrigCategoryCreateInput,
  token: string
): Promise<TrigCategory> {
  return apiPost<TrigCategory>(`/v1/admin/types/categories`, data, token);
}

/**
 * Update an existing category (admin)
 */
export async function updateCategory(
  categoryId: number,
  data: TrigCategoryUpdateInput,
  token: string
): Promise<TrigCategory> {
  return apiPatch<TrigCategory>(
    `/v1/admin/types/categories/${categoryId}`,
    data,
    token
  );
}

/**
 * Delete a category (admin)
 * Will fail if any types are assigned to this category.
 */
export async function deleteCategory(
  categoryId: number,
  token: string
): Promise<void> {
  const apiBase = import.meta.env.VITE_API_BASE as string;
  const response = await fetch(
    `${apiBase}/v1/admin/types/categories/${categoryId}`,
    {
      method: "DELETE",
      headers: {
        Authorization: `Bearer ${token}`,
      },
    }
  );

  if (!response.ok) {
    const text = await response.text().catch(() => "");
    throw new Error(`HTTP ${response.status}: ${text || response.statusText}`);
  }
}

/**
 * Reorder categories (admin)
 */
export async function reorderCategories(
  order: number[],
  token: string
): Promise<TrigCategory[]> {
  return apiPost<TrigCategory[]>(
    `/v1/admin/types/categories/reorder`,
    { order },
    token
  );
}

/**
 * Create a new type (admin)
 */
export async function createType(
  data: TrigTypeCreateInput,
  token: string
): Promise<TrigTypeWithCategory> {
  return apiPost<TrigTypeWithCategory>(`/v1/admin/types/types`, data, token);
}

/**
 * Update an existing type (admin)
 */
export async function updateType(
  typeId: number,
  data: TrigTypeUpdateInput,
  token: string
): Promise<TrigTypeWithCategory> {
  return apiPatch<TrigTypeWithCategory>(
    `/v1/admin/types/types/${typeId}`,
    data,
    token
  );
}

/**
 * Delete a type (admin)
 * Will fail if any trigpoints are using this type.
 */
export async function deleteType(
  typeId: number,
  token: string
): Promise<void> {
  const apiBase = import.meta.env.VITE_API_BASE as string;
  const response = await fetch(`${apiBase}/v1/admin/types/types/${typeId}`, {
    method: "DELETE",
    headers: {
      Authorization: `Bearer ${token}`,
    },
  });

  if (!response.ok) {
    const text = await response.text().catch(() => "");
    throw new Error(`HTTP ${response.status}: ${text || response.statusText}`);
  }
}

/**
 * Reorder types within a category (admin)
 */
export async function reorderTypes(
  categoryId: number,
  order: number[],
  token: string
): Promise<TrigType[]> {
  return apiPost<TrigType[]>(
    `/v1/admin/types/types/reorder`,
    { category_id: categoryId, order },
    token
  );
}

/**
 * Get usage count for a type (admin)
 */
export async function fetchTypeUsage(
  typeId: number,
  token: string
): Promise<TrigTypeUsage> {
  return apiGet<TrigTypeUsage>(`/v1/admin/types/types/${typeId}/usage`, token);
}

// ============================================================================
// Status Admin Types and Functions
// ============================================================================

/**
 * Status record
 */
export interface Status {
  id: number;
  name: string;
  descr: string;
  limit_descr: string;
}

/**
 * Input for creating a new status
 */
export interface StatusCreateInput {
  id: number;
  name: string;
  descr: string;
  limit_descr: string;
}

/**
 * Input for updating a status
 */
export interface StatusUpdateInput {
  name?: string;
  descr?: string;
  limit_descr?: string;
}

/**
 * Status usage response
 */
export interface StatusUsage {
  status_id: number;
  usage_count: number;
}

/**
 * Get all statuses (admin)
 */
export async function fetchAllStatuses(token: string): Promise<Status[]> {
  return apiGet<Status[]>(`/v1/admin/status/statuses`, token);
}

/**
 * Create a new status (admin)
 */
export async function createStatus(
  data: StatusCreateInput,
  token: string
): Promise<Status> {
  return apiPost<Status>(`/v1/admin/status/statuses`, data, token);
}

/**
 * Update a status (admin)
 */
export async function updateStatus(
  statusId: number,
  data: StatusUpdateInput,
  token: string
): Promise<Status> {
  return apiPatch<Status>(`/v1/admin/status/statuses/${statusId}`, data, token);
}

/**
 * Delete a status (admin)
 * Will fail if any trigpoints are using this status.
 */
export async function deleteStatus(
  statusId: number,
  token: string
): Promise<void> {
  const apiBase = import.meta.env.VITE_API_BASE as string;
  const response = await fetch(`${apiBase}/v1/admin/status/statuses/${statusId}`, {
    method: "DELETE",
    headers: {
      Authorization: `Bearer ${token}`,
    },
  });

  if (!response.ok) {
    const text = await response.text().catch(() => "");
    throw new Error(`HTTP ${response.status}: ${text || response.statusText}`);
  }
}

/**
 * Get usage count for a status (admin)
 */
export async function fetchStatusUsage(
  statusId: number,
  token: string
): Promise<StatusUsage> {
  return apiGet<StatusUsage>(`/v1/admin/status/statuses/${statusId}/usage`, token);
}

// ============================================================================
// Condition Admin Types and Functions
// ============================================================================

/**
 * Condition record
 */
export interface Condition {
  code: string;
  name: string;
  description: string | null;
  icon_file: string | null;
  trig_colour: string | null;
  log_colour: string | null;
  similar_codes: string | null;
  wiki_url: string | null;
  sort_order: number;
}

/**
 * Input for creating a new condition
 */
export interface ConditionCreateInput {
  code: string;
  name: string;
  sort_order: number;
  description?: string;
  icon_file?: string;
  trig_colour?: string;
  log_colour?: string;
  similar_codes?: string;
  wiki_url?: string;
}

/**
 * Input for updating a condition
 */
export interface ConditionUpdateInput {
  name?: string;
  description?: string;
  icon_file?: string;
  trig_colour?: string;
  log_colour?: string;
  similar_codes?: string;
  wiki_url?: string;
  sort_order?: number;
}

/**
 * Condition usage response
 */
export interface ConditionUsage {
  code: string;
  usage_count: number;
}

/**
 * Get all conditions (admin)
 */
export async function fetchAllConditions(token: string): Promise<Condition[]> {
  return apiGet<Condition[]>(`/v1/admin/condition/conditions`, token);
}

/**
 * Create a new condition (admin)
 */
export async function createCondition(
  data: ConditionCreateInput,
  token: string
): Promise<Condition> {
  return apiPost<Condition>(`/v1/admin/condition/conditions`, data, token);
}

/**
 * Update a condition (admin)
 */
export async function updateCondition(
  code: string,
  data: ConditionUpdateInput,
  token: string
): Promise<Condition> {
  return apiPatch<Condition>(`/v1/admin/condition/conditions/${code}`, data, token);
}

/**
 * Delete a condition (admin)
 * Will fail if any logs are using this condition.
 */
export async function deleteCondition(
  code: string,
  token: string
): Promise<void> {
  const apiBase = import.meta.env.VITE_API_BASE as string;
  const response = await fetch(`${apiBase}/v1/admin/condition/conditions/${code}`, {
    method: "DELETE",
    headers: {
      Authorization: `Bearer ${token}`,
    },
  });

  if (!response.ok) {
    const text = await response.text().catch(() => "");
    throw new Error(`HTTP ${response.status}: ${text || response.statusText}`);
  }
}

/**
 * Get usage count for a condition (admin)
 */
export async function fetchConditionUsage(
  code: string,
  token: string
): Promise<ConditionUsage> {
  return apiGet<ConditionUsage>(`/v1/admin/condition/conditions/${code}/usage`, token);
}

// ============================================================================
// Historic Use / Recent Use Admin Types and Functions
// ============================================================================

/**
 * Which lookup: "historic" (trig.historic_use) or "current" (trig.current_use,
 * shown as "Recent use")
 */
export type TrigUseKind = "historic" | "current";

/**
 * Historic or recent use value. The name is what's stored on trigs.
 */
export interface TrigUse {
  id: number;
  name: string;
  description: string | null;
  sort_order: number;
}

export interface TrigUseCreateInput {
  name: string;
  description?: string;
  sort_order: number;
}

export interface TrigUseUpdateInput {
  name?: string;
  description?: string;
  sort_order?: number;
}

export interface TrigUseUsage {
  id: number;
  usage_count: number;
}

/**
 * Get all values of a kind (admin)
 */
export async function fetchAllTrigUses(
  kind: TrigUseKind,
  token: string
): Promise<TrigUse[]> {
  return apiGet<TrigUse[]>(`/v1/admin/trig-use/${kind}`, token);
}

/**
 * Create a value (admin)
 */
export async function createTrigUse(
  kind: TrigUseKind,
  data: TrigUseCreateInput,
  token: string
): Promise<TrigUse> {
  return apiPost<TrigUse>(`/v1/admin/trig-use/${kind}`, data, token);
}

/**
 * Update a value (admin). A new name is applied to every trig using the old one.
 */
export async function updateTrigUse(
  kind: TrigUseKind,
  id: number,
  data: TrigUseUpdateInput,
  token: string
): Promise<TrigUse> {
  return apiPatch<TrigUse>(`/v1/admin/trig-use/${kind}/${id}`, data, token);
}

/**
 * Delete a value (admin). Will fail if any trigpoints are using it.
 */
export async function deleteTrigUse(
  kind: TrigUseKind,
  id: number,
  token: string
): Promise<void> {
  const apiBase = import.meta.env.VITE_API_BASE as string;
  const response = await fetch(`${apiBase}/v1/admin/trig-use/${kind}/${id}`, {
    method: "DELETE",
    headers: {
      Authorization: `Bearer ${token}`,
    },
  });

  if (!response.ok) {
    const text = await response.text().catch(() => "");
    throw new Error(`HTTP ${response.status}: ${text || response.statusText}`);
  }
}

/**
 * Get the number of trigpoints using a value (admin)
 */
export async function fetchTrigUseUsage(
  kind: TrigUseKind,
  id: number,
  token: string
): Promise<TrigUseUsage> {
  return apiGet<TrigUseUsage>(`/v1/admin/trig-use/${kind}/${id}/usage`, token);
}

// ============================================================================
// Trig Variant Admin Types and Functions
// ============================================================================

/**
 * A variant in the admin listing, with how many trigpoints record it
 */
export interface TrigVariantAdmin {
  id: number;
  code: string;
  name: string;
  sort_order: number;
  trig_count: number;
}

/**
 * A variant group (e.g. Detector material), the types offering it and its
 * variants in display order
 */
export interface VariantGroupAdmin {
  code: string;
  name: string;
  type_names: string[];
  variants: TrigVariantAdmin[];
}

export interface TrigVariant {
  id: number;
  group_code: string;
  group_name: string;
  code: string;
  name: string;
  sort_order: number;
}

/**
 * A new variant. A group code that doesn't exist yet starts a new group,
 * which then needs a group name.
 */
export interface TrigVariantCreateInput {
  group_code: string;
  group_name?: string;
  code: string;
  name: string;
  sort_order: number;
}

export interface TrigVariantUpdateInput {
  name?: string;
  sort_order?: number;
}

/**
 * Get every variant group with its variants (admin)
 */
export async function fetchVariantGroupsAdmin(token: string): Promise<VariantGroupAdmin[]> {
  return apiGet<VariantGroupAdmin[]>("/v1/admin/variants", token);
}

/**
 * Create a variant, in an existing or a new group (admin)
 */
export async function createVariant(
  data: TrigVariantCreateInput,
  token: string
): Promise<TrigVariant> {
  return apiPost<TrigVariant>("/v1/admin/variants", data, token);
}

/**
 * Update a variant's name and/or order (admin). Its code can't change.
 */
export async function updateVariant(
  id: number,
  data: TrigVariantUpdateInput,
  token: string
): Promise<TrigVariant> {
  return apiPatch<TrigVariant>(`/v1/admin/variants/${id}`, data, token);
}

/**
 * Rename a variant group (admin). Its code can't change.
 */
export async function renameVariantGroup(
  groupCode: string,
  name: string,
  token: string
): Promise<{ code: string; name: string }> {
  return apiPatch<{ code: string; name: string }>(
    `/v1/admin/variants/groups/${encodeURIComponent(groupCode)}`,
    { name },
    token
  );
}

/**
 * Delete a variant (admin). Fails if any trigpoints record it, or if it's the
 * last of a group that types still offer.
 */
export async function deleteVariant(id: number, token: string): Promise<void> {
  const response = await fetch(`${API_BASE}/v1/admin/variants/${id}`, {
    method: "DELETE",
    headers: {
      Authorization: `Bearer ${token}`,
    },
  });

  if (!response.ok) {
    const text = await response.text().catch(() => "");
    parseAndThrowError(response.status, text, response.statusText);
  }
}

// ============================================================================
// Public Conditions API (no auth required)
// ============================================================================

/**
 * Get all conditions (public, cached)
 */
export async function fetchPublicConditions(): Promise<Condition[]> {
  const apiBase = import.meta.env.VITE_API_BASE as string;
  const response = await fetch(`${apiBase}/v1/conditions`);
  if (!response.ok) {
    throw new Error("Failed to fetch conditions");
  }
  return response.json();
}

/**
 * Get a single condition by code (public, cached)
 */
export async function fetchPublicConditionByCode(
  code: string
): Promise<Condition> {
  const apiBase = import.meta.env.VITE_API_BASE as string;
  const response = await fetch(`${apiBase}/v1/conditions/${code}`);
  if (!response.ok) {
    throw new Error(`Failed to fetch condition ${code}`);
  }
  return response.json();
}

// ============================================================================
// OS Net Comparison Types and Functions (admin)
// ============================================================================

export interface OSNetStationData {
  code?: string;
  easting?: number;
  northing?: number;
  gridref?: string;
  height?: number;
  lat_dms?: string;
  lon_dms?: string;
}

export interface DBStationData {
  trig_id?: number;
  waypoint?: string;
  name?: string;
  stn_number_active?: string;
  easting?: number;
  northing?: number;
  gridref?: string;
  height?: number;
}

export interface StationDifference {
  station_code: string;
  difference_type: 
    | "new_in_osnet" 
    | "missing_from_osnet" 
    | "coordinate_mismatch" 
    | "unmatched_db"
    | "destroyed_not_in_db"
    | "legacy_not_in_db";
  description: string;
  osnet_data?: OSNetStationData;
  db_data?: DBStationData;
  distance_metres?: number;
  osnet_section?: number;
  osnet_section_name?: string;
}

export interface OSNetComparisonResponse {
  osnet_count: number;
  osnet_current_count: number;
  osnet_legacy_count: number;
  osnet_destroyed_count: number;
  db_count: number;
  matched_count: number;
  differences: StationDifference[];
  osnet_fetch_time: string;
  changelog_entries: string[];
  new_in_osnet_count: number;
  missing_from_osnet_count: number;
  coordinate_mismatch_count: number;
  unmatched_db_count: number;
  destroyed_not_in_db_count: number;
  legacy_not_in_db_count: number;
}

/**
 * Fetch OS Net comparison data (admin)
 */
export async function fetchOSNetComparison(
  token: string,
  forceRefresh: boolean = false
): Promise<OSNetComparisonResponse> {
  const params = forceRefresh ? "?force_refresh=true" : "";
  return apiGet<OSNetComparisonResponse>(`/v1/admin/osnet/comparison${params}`, token);
}

/**
 * Clear OS Net cache (admin)
 */
export async function clearOSNetCache(token: string): Promise<void> {
  const apiBase = import.meta.env.VITE_API_BASE as string;
  const response = await fetch(`${apiBase}/v1/admin/osnet/cache/clear`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
    },
  });
  if (!response.ok) {
    const text = await response.text().catch(() => "");
    throw new Error(`HTTP ${response.status}: ${text || response.statusText}`);
  }
}

// ============================================================================
// Ireland Import Comparison Types and Functions (admin)
// ============================================================================

export interface IrelandCSVRowData {
  csv_row_index: number;
  station_name: string;
  osi_ni_no: string;
  eastings: number;
  northings: number;
  height: number | null;
  fb_sort: string;
  fb_number: string;
  date_built: string;
  order: string;
  dr: string;
  grid_ref: string;
  notes: string;
}

export interface IrelandDBTrigData {
  trig_id: number;
  waypoint: string;
  name: string;
  fb_number: string;
  stn_number: string;
  osgb_eastings: number;
  osgb_northings: number;
  osgb_gridref: string;
  osgb_height: number | null;
  condition: string;
  historic_use: string;
  current_use: string;
  status_id: number;
  type_id: number | null;
  has_non_irish_gridref: boolean;
  area_name: string;
}

export interface IrelandFieldDifference {
  field_name: string;
  csv_value: string | null;
  db_value: string | null;
}

export interface IrelandComparisonItem {
  category:
    | "matched_identical"
    | "matched_different"
    | "ambiguous"
    | "new_in_csv"
    | "orphan_in_db";
  csv_data: IrelandCSVRowData | null;
  db_data: IrelandDBTrigData | null;
  additional_db_matches: IrelandDBTrigData[];
  differences: IrelandFieldDifference[];
  distance_metres: number | null;
  description: string;
}

export interface IrelandImportComparisonResponse {
  csv_count: number;
  db_irish_count: number;
  matched_identical_count: number;
  matched_different_count: number;
  ambiguous_count: number;
  new_in_csv_count: number;
  orphan_in_db_count: number;
  non_irish_gridref_count: number;
  items: IrelandComparisonItem[];
}

/**
 * Fetch Ireland import comparison data (admin)
 */
export async function fetchIrelandImportComparison(
  token: string
): Promise<IrelandImportComparisonResponse> {
  return apiGet<IrelandImportComparisonResponse>(
    "/v1/admin/ireland-import/comparison",
    token
  );
}

/**
 * Apply Ireland25 CSV data to an existing trig (admin)
 */
export async function applyIrelandImportCSV(
  token: string,
  trigId: number,
  csvRowIndex: number,
  adminComment: string = "Ireland25 import: applied CSV data"
): Promise<TrigAdminDetail> {
  const apiBase = import.meta.env.VITE_API_BASE as string;
  const response = await fetch(
    `${apiBase}/v1/admin/ireland-import/apply/${trigId}`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        csv_row_index: csvRowIndex,
        admin_comment: adminComment,
      }),
    }
  );
  if (!response.ok) {
    const text = await response.text().catch(() => "");
    throw new Error(`HTTP ${response.status}: ${text || response.statusText}`);
  }
  return response.json();
}

/**
 * Create a new trig from Ireland25 CSV data (admin)
 */
export async function createTrigFromIrelandCSV(
  token: string,
  csvRowIndex: number,
  adminComment: string = "Ireland25 import: created from CSV"
): Promise<TrigAdminDetail> {
  const apiBase = import.meta.env.VITE_API_BASE as string;
  const response = await fetch(
    `${apiBase}/v1/admin/ireland-import/create`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        csv_row_index: csvRowIndex,
        admin_comment: adminComment,
      }),
    }
  );
  if (!response.ok) {
    const text = await response.text().catch(() => "");
    throw new Error(`HTTP ${response.status}: ${text || response.statusText}`);
  }
  return response.json();
}

export interface IrelandBulkCreateResponse {
  created_count: number;
  failed_count: number;
  total_new_in_csv: number;
  created: { csv_row_index: number; station_name: string; trig_id: number; waypoint: string }[];
  failed: { csv_row_index: number; station_name: string; error: string }[];
}

/**
 * Bulk-create all unmatched Ireland25 CSV rows as new trigs (admin)
 */
export async function bulkCreateTrigsFromIrelandCSV(
  token: string,
  adminComment: string = "Ireland25 import: bulk created from CSV"
): Promise<IrelandBulkCreateResponse> {
  const apiBase = import.meta.env.VITE_API_BASE as string;
  const response = await fetch(
    `${apiBase}/v1/admin/ireland-import/bulk-create`,
    {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        admin_comment: adminComment,
      }),
    }
  );
  if (!response.ok) {
    const text = await response.text().catch(() => "");
    throw new Error(`HTTP ${response.status}: ${text || response.statusText}`);
  }
  return response.json();
}

// ============================================================================
// Experiment Endpoints
// ============================================================================

/**
 * Coordinate discrepancy item for experiments page
 */
export interface CoordinateDiscrepancyItem {
  trig_id: number;
  waypoint: string;
  name: string;
  condition: string;
  condition_name: string;
  condition_icon: string;
  dist_wgs_osgb: number | null;
  dist_osgb_osgb: number | null;
  /** Distance between current WGS84 and original WGS84 coordinates */
  dist_wgs_original: number | null;
}

/**
 * Paginated response for coordinate discrepancies
 */
export interface CoordinateDiscrepancyResponse {
  items: CoordinateDiscrepancyItem[];
  total: number;
  page: number;
  per_page: number;
  total_pages: number;
}

/**
 * Sort field options for coordinate discrepancies
 */
export type CoordinateDiscrepancySortField =
  | "waypoint"
  | "name"
  | "dist_wgs_osgb"
  | "dist_osgb_osgb"
  | "dist_wgs_original";

/**
 * Filter options for 'Moved' condition trigpoints
 */
export type MovedFilter = "all" | "exclude_moved" | "only_moved";

/**
 * Fetch coordinate discrepancies for experiments page
 */
export async function fetchCoordinateDiscrepancies(params: {
  page?: number;
  per_page?: number;
  sort_by?: CoordinateDiscrepancySortField;
  sort_order?: "asc" | "desc";
  min_dist_wgs_osgb?: number;
  min_dist_osgb_osgb?: number;
  exclude_irish?: boolean;
  moved_filter?: MovedFilter;
}): Promise<CoordinateDiscrepancyResponse> {
  const apiBase = import.meta.env.VITE_API_BASE as string;
  const queryParams = new URLSearchParams();

  if (params.page !== undefined) queryParams.set("page", params.page.toString());
  if (params.per_page !== undefined)
    queryParams.set("per_page", params.per_page.toString());
  if (params.sort_by !== undefined) queryParams.set("sort_by", params.sort_by);
  if (params.sort_order !== undefined)
    queryParams.set("sort_order", params.sort_order);
  if (params.min_dist_wgs_osgb !== undefined)
    queryParams.set("min_dist_wgs_osgb", params.min_dist_wgs_osgb.toString());
  if (params.min_dist_osgb_osgb !== undefined)
    queryParams.set("min_dist_osgb_osgb", params.min_dist_osgb_osgb.toString());
  if (params.exclude_irish !== undefined)
    queryParams.set("exclude_irish", params.exclude_irish.toString());
  if (params.moved_filter !== undefined)
    queryParams.set("moved_filter", params.moved_filter);

  const response = await fetch(
    `${apiBase}/v1/experiment/coordinate-discrepancies?${queryParams.toString()}`
  );

  if (!response.ok) {
    const text = await response.text().catch(() => "");
    throw new Error(`HTTP ${response.status}: ${text || response.statusText}`);
  }

  return response.json();
}


// ============================================================================
// Site news
// ============================================================================

/** A published news item. Dates are UK dates, as YYYY-MM-DD. */
export interface SiteNewsItem {
  id: number;
  title: string;
  summary: string;
  link: string | null;
  is_important: boolean;
  publish_on: string;
  expires_on: string | null;
}

/** A news item in the admin listing */
export interface SiteNewsAdminItem extends SiteNewsItem {
  is_draft: boolean;
  status: "draft" | "scheduled" | "live" | "expired";
  created_at: string;
  updated_at: string;
}

export interface SiteNewsInput {
  title: string;
  summary: string;
  link: string | null;
  is_important: boolean;
  is_draft: boolean;
  publish_on: string;
  expires_on: string | null;
}

/** Published news, newest first. The archive includes expired items. */
export async function fetchSiteNews(archive = false): Promise<SiteNewsItem[]> {
  return apiGet<SiteNewsItem[]>(`/v1/news${archive ? "?include_expired=true" : ""}`);
}

/** Every news item, drafts included (admin) */
export async function fetchSiteNewsAdmin(token: string): Promise<SiteNewsAdminItem[]> {
  return apiGet<SiteNewsAdminItem[]>("/v1/admin/news", token);
}

/** Post a news item (admin) */
export async function createSiteNews(
  data: SiteNewsInput,
  token: string
): Promise<SiteNewsAdminItem> {
  return apiPost<SiteNewsAdminItem>("/v1/admin/news", data, token);
}

/** Edit a news item (admin) */
export async function updateSiteNews(
  id: number,
  data: Partial<SiteNewsInput>,
  token: string
): Promise<SiteNewsAdminItem> {
  return apiPatch<SiteNewsAdminItem>(`/v1/admin/news/${id}`, data, token);
}

/** Delete a news item, from the archive too (admin) */
export async function deleteSiteNews(id: number, token: string): Promise<void> {
  const response = await fetch(`${API_BASE}/v1/admin/news/${id}`, {
    method: "DELETE",
    headers: { Authorization: `Bearer ${token}` },
  });

  if (!response.ok) {
    const text = await response.text().catch(() => "");
    parseAndThrowError(response.status, text, response.statusText);
  }
}
