// Friendly names for the API types generated from the backend's OpenAPI spec.
// Don't write API types by hand; when the backend changes:
//   cd backend && .venv/bin/python -m scripts.export_openapi   (writes frontend/openapi.json)
//   cd frontend && pnpm gen:api                                 (writes src/lib/api-schema.d.ts)
// backend/tests/test_openapi.py fails while openapi.json is stale.
//
// FastAPI splits a schema into "-Input" (request) and "-Output" (response)
// variants when a field has a default; responses use -Output.

import type { components, operations, paths } from "./api-schema";

type Schemas = components["schemas"];

export type { components, operations, paths };

// Jobs
export type JobStatus = Schemas["JobStatus"];
export type JobSort = Schemas["JobSort"];
export type SortOrder = Schemas["SortOrder"];
export type Job = Schemas["JobRead"];
export type JobListItem = Schemas["JobListItem"];
export type JobPage = Schemas["JobPage"];
export type JobCreate = Schemas["JobCreate"];
export type JobUpdate = Schemas["JobUpdate"];
export type JobBulkCreate = Schemas["JobBulkCreate"];
export type JobBulkResult = Schemas["JobBulkResult"];
export type TailorRequest = Schemas["TailorRequest"];

// Drafts
export type DraftStatus = Schemas["DraftStatus"];
export type DraftSummary = Schemas["DraftSummary"];
export type TailoredDraft = Schemas["DraftRead"];
export type DraftChecks = Schemas["DraftChecks"];
export type PdfInfo = Schemas["PdfInfo"];
export type TailoredContent = Schemas["TailoredContent-Output"];
/** The body of PATCH /drafts/{id}/content. */
export type TailoredContentInput = Schemas["TailoredContent-Input"];
export type TailoredSection = Schemas["TailoredSection"];
export type TailoredBullet = Schemas["TailoredBullet"];
export type AddedKeyword = Schemas["AddedKeyword"];

// Applications
export type ApplicationStatus = Schemas["ApplicationStatus"];
export type ApplicationSort = Schemas["ApplicationSort"];
export type Application = Schemas["ApplicationRead"];
export type ApplicationListItem = Schemas["ApplicationListItem"];
export type ApplicationPage = Schemas["ApplicationPage"];
export type ApplicationCounts = Schemas["ApplicationCounts"];
export type ApplicationCreate = Schemas["ApplicationCreate"];
export type ApplicationUpdate = Schemas["ApplicationUpdate"];
export type ApplicationEvent = Schemas["ApplicationEventRead"];
export type StatusChange = Schemas["StatusChange"];

// Master CV
export type MasterCV = Schemas["MasterCVRead"];
/** A row of GET /cv/versions: the summary plus how many drafts used it. */
export type MasterCVVersion = Schemas["MasterCVVersion"];
export type MasterCVData = Schemas["MasterCVData-Output"];
export type CVImport = Schemas["CVImport"];
export type MasterCVCreate = Schemas["MasterCVCreate"];
export type Experience = Schemas["Experience-Output"];
export type Project = Schemas["Project-Output"];
export type Highlight = Schemas["Highlight"];
export type Education = Schemas["Education"];
export type SkillGroup = Schemas["SkillGroup"];
export type CvLink = Schemas["Link"];

// Settings
export type SettingsRead = Schemas["SettingsRead"];
export type SettingsValues = Schemas["SettingsValues"];
export type SettingsPatch = Schemas["SettingsPatch"];
export type SettingSource = SettingsRead["source"][string];
export type SearchPrefs = Schemas["SearchPrefs"];
export type Companies = Schemas["Companies"];
export type OnboardingRead = Schemas["OnboardingRead"];
export type OnboardingAnswers = Schemas["OnboardingAnswers"];
export type Level = OnboardingAnswers["levels"][number];
export type CompanyBoard = Schemas["CompanyBoard"];
export type CompanyCheck = Schemas["CompanyCheck"];
export type CompanyCheckRequest = Schemas["CompanyCheckRequest"];
export type ConnectionTest = Schemas["ConnectionTest"];
export type SecretsRead = Schemas["SecretsRead"];
export type ImapWrite = Schemas["ImapWrite"];

// Accounts
export type User = Schemas["UserRead"];

// Errors
export type HTTPValidationError = Schemas["HTTPValidationError"];
