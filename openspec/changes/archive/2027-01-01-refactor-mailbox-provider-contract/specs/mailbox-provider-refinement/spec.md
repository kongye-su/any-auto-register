# Mailbox Provider Refinement Spec Delta

## MODIFIED Requirements

### Requirement: Unified default polling for wait_for_code and wait_for_link
`BaseMailbox` SHALL provide default implementations of `wait_for_code` and `wait_for_link` built on a shared polling loop that reuses `list_messages` and `get_message` with consistent `before_ids` deduplication, `keyword=""` default filtering, 6-digit code extraction regex, `extract_verification_link` matching, polling interval, and `TimeoutError` reporting. Only explicit wait operations SHALL enter the polling loop; ordinary list and detail reads MUST NOT poll or wait for new messages.

#### Scenario: Extracting code or link through base default polling
- **WHEN** a mailbox driver implements `list_messages` and `get_message` and a caller invokes `wait_for_code` or `wait_for_link` with `before_ids`
- **THEN** `BaseMailbox` skips IDs in `before_ids`, applies case-insensitive `keyword` filtering when provided, extracts the matching verification code or link from newly arrived messages, and raises `TimeoutError` on expiration with uniform behavior across drivers

#### Scenario: Keyword exists only in the message detail
- **WHEN** a new message summary does not contain the requested keyword but its full detail body does
- **THEN** the waiting operation fetches that message's detail and evaluates its body before rejecting the message, allowing code or link extraction from the detail

#### Scenario: Ordinary list read does not trigger polling
- **WHEN** a caller invokes `list_messages` rather than `wait_for_code` or `wait_for_link`
- **THEN** the provider performs a single list fetch and returns immediately without entering the verification polling loop

## ADDED Requirements

### Requirement: Registration mailbox methods remain available
Platform 调用方 SHALL 继续使用 `get_current_ids()` 获取旧邮件快照，并使用 `wait_for_code()`、`wait_for_link()` 完成注册验证。邮箱分配更名为 `acquire_mailbox()` 后，这三个方法的参数与注册语义 SHALL 保持不变；`on_registration_event()` 钩子 SHALL 保留其默认行为与委托方式。

#### Scenario: Platform registers with a newly acquired mailbox
- **WHEN** Platform 通过 `acquire_mailbox()` 获取邮箱、记录当前邮件 ID 快照、触发验证邮件并等待验证码或链接
- **THEN** 等待流程排除快照中的旧邮件并成功提取新邮件中的验证码或验证链接

### Requirement: Fallback mailbox delegates all operations consistently
`FallbackMailbox` SHALL 在 `acquire_mailbox()` 成功时确定实际供应商，并将后续 `list_messages()`、`get_message()`、`get_current_ids()`、`wait_for_code()`、`wait_for_link()` 及 `on_registration_event()` 全部委托给该邮箱对应的供应商。读取失败 MUST NOT 切换并分配另一个新邮箱。

#### Scenario: Read a mailbox allocated by a fallback candidate
- **WHEN** 邮箱由某个候选供应商成功分配，调用方随后读取列表、详情或等待验证
- **THEN** 所有操作均使用同一供应商及同一邮箱的访问上下文
