# platform-registration-orchestration Specification

## Purpose

Defines the registration orchestration boundary in `app/platforms/` and the direct registration contract exposed by platform plugins, ensuring flat mode routing, lazy resource lifecycle management, OAuth precondition enforcement, and consistent account convergence without adapter or flow indirection layers.

## Requirements

### Requirement: Flat three-way registration routing
The orchestration layer SHALL resolve the target platform's executor type and identity material, then route each registration attempt directly to one of three platform registration modes: OAuth registration when the identity mode is `oauth_browser`, browser registration when the identity mode is `mailbox` with a `headless` or `headed` executor, or protocol registration when the identity mode is `mailbox` with a `protocol` executor.

#### Scenario: Route OAuth identity regardless of protocol or browser executor
- **WHEN** a registration attempt uses `oauth_browser` identity mode with an executor permitted by the platform's OAuth executor policy
- **THEN** the orchestrator invokes the platform's single OAuth registration entry point without branching across separate protocol and browser OAuth flows

#### Scenario: Route mailbox browser registration
- **WHEN** a registration attempt uses `mailbox` identity mode with `headless` or `headed` executor
- **THEN** the orchestrator verifies that a resolved mailbox identity and email exist and invokes the platform's browser registration entry point

#### Scenario: Route mailbox protocol registration
- **WHEN** a registration attempt uses `mailbox` identity mode with `protocol` executor
- **THEN** the orchestrator verifies that a resolved mailbox identity and email exist and invokes the platform's protocol registration entry point

#### Scenario: Reject unsupported registration mode
- **WHEN** the requested executor or identity mode is not supported by the target platform, or the platform does not implement the selected registration entry point
- **THEN** the orchestrator fails the attempt with an explicit unsupported-registration error before running downstream steps

### Requirement: OAuth precondition validation
The orchestration layer SHALL enforce platform-declared OAuth executor constraints and headless browser reuse requirements before invoking a platform's OAuth registration entry point.

#### Scenario: Reject disallowed OAuth executor
- **WHEN** a platform restricts OAuth registration to specific executors (for example `headed` only) and a registration attempt requests an executor outside that set
- **THEN** the orchestrator rejects the attempt with an unsupported-registration error

#### Scenario: Enforce browser reuse in headless OAuth mode
- **WHEN** a platform requires reusable browser state for headless OAuth and the resolved OAuth identity provides neither a Chrome user data directory nor a CDP URL
- **THEN** the orchestrator rejects the attempt with a browser-reuse-required error

#### Scenario: Allow headless OAuth with reusable browser profile or CDP
- **WHEN** a platform requires reusable browser state for headless OAuth and the resolved OAuth identity provides either a Chrome user data directory or a CDP URL
- **THEN** the orchestrator proceeds to invoke the platform's OAuth registration entry point

### Requirement: Lazy registration resource acquisition and automatic cleanup
The orchestration layer SHALL provide registration attempts with a runtime environment that acquires verification resources (OTP callbacks, verification link callbacks, SMS phone callbacks, captcha solvers, and HTTP/browser executors) only when requested by the platform and automatically releases acquired resources when registration exits.

#### Scenario: Phone resource is not allocated unless requested
- **WHEN** a browser registration runs for a platform that does not request SMS phone verification
- **THEN** no SMS phone callback or activation resource is allocated during the registration attempt

#### Scenario: Phone resource cleanup runs on success and failure
- **WHEN** a platform requests an SMS phone callback during registration and the registration subsequently succeeds or raises an exception
- **THEN** the orchestrator's resource scope invokes the phone cleanup handler before returning or propagating the error

#### Scenario: Shared executor is closed on exit
- **WHEN** a platform requests a managed protocol or browser executor from the registration environment
- **THEN** the orchestrator closes that executor automatically when the registration scope exits, whether registration succeeded or failed

### Requirement: Captcha resolution and Turnstile fallback in orchestration layer
The orchestration layer SHALL resolve configured captcha providers according to the requested solver setting, executor mode, and platform captcha priority order, including sequential Turnstile fallback across configured candidates.

#### Scenario: Explicit captcha provider must be configured
- **WHEN** a registration requests a specific captcha solver key that is not configured
- **THEN** requesting captcha from the registration environment raises a configuration error

#### Scenario: Turnstile fallback tries configured providers in order
- **WHEN** a platform solves a Turnstile challenge via the registration environment and the first candidate provider fails or returns an empty token
- **THEN** the environment logs the failure and tries the next configured candidate until a non-empty token is returned or all candidates fail

### Requirement: Registration result convergence and identity metadata attachment
The orchestration layer SHALL convert each platform's structured registration result into an account domain object and attach the resolved identity snapshot, verification mailbox details, and mailbox provider resource entries to the account metadata.

#### Scenario: Convert mailbox registration result into account with identity snapshot
- **WHEN** a mailbox registration completes and returns a structured registration result
- **THEN** the orchestrator produces an account with normalized status, platform name, credentials, `extra["identity"]`, `extra["verification_mailbox"]`, and a mailbox entry in `extra["provider_resources"]`

#### Scenario: Convert OAuth registration result without mailbox metadata
- **WHEN** an OAuth registration completes without an associated mailbox account
- **THEN** the orchestrator produces an account with `extra["identity"]` recording the OAuth provider and browser reuse fields, and does not attach a `verification_mailbox` entry

### Requirement: Direct platform registration contract without adapter or flow indirection
Platform plugins SHALL implement registration directly through optional protocol, browser, and OAuth entry points receiving the registration environment and returning a structured registration result, without constructing intermediate adapter or flow objects.

#### Scenario: Platform implements only its supported registration modes
- **WHEN** a platform supports only protocol mailbox registration (such as a passwordless magic-link platform)
- **THEN** the platform implements only the protocol registration entry point and leaves browser and OAuth entry points unimplemented

### Requirement: Behavior parity with the pre-refactor registration flow
The orchestration refactor SHALL NOT change any externally visible behavior of registration: per-platform route selection, executor resolution order, identity resolution, password generation, OTP and verification-link wait parameters (keyword, timeout, code pattern), captcha provider priority, phone resource acquisition and cleanup timing, the persisted `Account` fields and `extra` metadata, task log messages, and error messages SHALL remain identical to the pre-refactor implementation.

#### Scenario: Same platform method is selected as before
- **WHEN** a registration attempt is submitted with a given platform, executor type, and identity mode
- **THEN** the orchestrator invokes the same platform registration implementation, with the same worker arguments, as the pre-refactor `BasePlatform.register()` path

#### Scenario: Persisted account is unchanged
- **WHEN** a registration completes successfully
- **THEN** the saved `Account` (platform, email, password, user_id, region, token, status, trial_end_time, and every key under `extra`, including `identity`, `verification_mailbox`, and `provider_resources`) is identical to the pre-refactor result

#### Scenario: Failure and rejection behavior is unchanged
- **WHEN** a registration attempt fails because of an unsupported mode, a missing identity email, a missing captcha provider, an OAuth executor restriction, or a platform error
- **THEN** the task fails with the same error message and no account is persisted, matching the pre-refactor behavior
