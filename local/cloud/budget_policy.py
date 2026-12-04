"""Explicit process allowances and estimate-based response-room planning for pinned Pi 1.8.0."""
import math
import re

SUMMARY_CEILING = 8192
# Pi counts text on two scales: the request clamp estimates ceil(chars/3.5) per message
# (packages/ai/src/utils/estimate.ts, CHARS_PER_TOKEN), while the compaction check and
# summarize/branch paths estimate ceil(chars/4) (packages/coding-agent/src/core/compaction/compaction.ts).
# Both prefer the last assistant usage snapshot, so they agree only when every message is
# usage-denominated; text-only transcripts (first turn, no-usage restore, trailing tool output)
# make the compaction estimate up to this factor smaller. Threshold quantities crossing from
# planning into Pi's compaction domain are converted by it, so compaction fires no later than
# the intended clamp-domain boundary. Review: research/reserve-review-20261204/report.md (F1).
COMPACT_ESTIMATE_RATIO = 4.0 / 3.5


PROFILES = ('legacy', 'coding', 'long', 'max', 'summary')
# Evidence is tied to exact served ID + immutable config, never an alias/name prefix.
# Research: maximal-limits-20261204/{matrix.json,hosted-results.json}. No generation maximum measured.
DEEPSEEK_MAX = {
    'deepseek-v4-pro:0813': 'ecb497165d73b0caaf3752ff933f17749a150e89c8715555ab345b479feeba96',
    'deepseek-v4.1-flash': '59e7a5e66b31901d6b949f68d965e2964be790c18b251e7299ef259751ae67e2',
    'deepseek-v4.1-flash:1017': '59e7a5e66b31901d6b949f68d965e2964be790c18b251e7299ef259751ae67e2',
}


class BudgetError(ValueError):
    """An invalid or infeasible local planning choice."""


def integer(name, value, minimum=0):
    if type(value) is not int or not minimum <= value <= 2**53 - 1:
        raise BudgetError(f'{name} must be a safe integer >= {minimum}')
    return value


def request_budget(context, input_tokens, allowance):
    """Mirror the pinned clamp exactly; this does not validate oversized input.

    Domain note (review F7): the pinned clamp handles contextWindow <= 0 with an early
    return; the planner cannot express that domain and raises instead (catalog excludes it).
    """
    integer('context', context, 1)
    integer('input tokens', input_tokens)
    integer('allowance', allowance, 1)
    room = context - input_tokens - max(4096, math.ceil(input_tokens * 0.15))
    if room < 32768:
        room = min(32768, context - input_tokens - 4096)
    return min(allowance, max(1, room))


def input_limit(context, target):
    """Largest contiguous input range [0,I] supporting Q, including Pi's fallback."""
    integer('context', context, 1)
    integer('response target', target, 1)
    if target > context - 4096:
        raise BudgetError('Response target cannot fit beside Pi\'s fixed safety margin')
    if target <= 32768:
        return context - target - 4096
    # Above 32K the fallback cannot satisfy Q. Solve I + ceil(.15*I) <= C-Q.
    low, high = 0, context - target
    while low < high:
        middle = (low + high + 1) // 2
        if middle + max(4096, math.ceil(middle * 0.15)) <= context - target:
            low = middle
        else:
            high = middle - 1
    return low


def allowance_for(model, profile):
    """Select task policy without mutating saved service capacity or baseline allowance."""
    if profile not in PROFILES:
        raise BudgetError('Unknown cloud profile; choose ' + ', '.join(PROFILES))
    allowance = model['maxTokens']
    evidence = 'existing configured allowance; accepted request budget, not measured generation'
    if profile == 'coding':
        allowance = min(allowance, 65536)
        evidence = 'opt-in ordinary coding allowance'
    elif profile == 'summary':
        allowance = min(allowance, 8192)
        evidence = 'staged explicit summary request only; not enforced by launcher'
    elif profile == 'max' and model['id'] in DEEPSEEK_MAX:
        digest = DEEPSEEK_MAX[model['id']]
        source = model['contextSource']
        expected_source = ('https://registry.ollama.ai/v2/library/' + model['id'].split(':')[0]
                           + '/blobs/sha256:' + digest)
        if source != expected_source or model.get('servedMaxTokens', 0) < 393216:
            raise BudgetError('DeepSeek MAX evidence changed; independent review required')
        allowance = 393216
        evidence = ('documented DeepSeek 384K candidate; '
                    'all three IDs accepted HTTP200 and stream start (verification-20261204); '
                    'full 393216 generation unmeasured')
    return allowance, evidence


def plan(model, profile='legacy', *, response_target=None, tool_growth=16384,
         keep_recent=20000, overhead=16384, runway=16384, input_tokens=None):
    """Plan static compaction reserve; estimates and tool-growth bounds are caller assumptions."""
    for name, value in [('tool growth', tool_growth), ('retained history', keep_recent),
                        ('post-compaction overhead', overhead), ('compaction runway', runway)]:
        integer(name, value)
    context = model['contextWindow']
    allowance, evidence = allowance_for(model, profile)
    minimum_input = keep_recent + overhead + runway + tool_growth
    feasible = request_budget(context, minimum_input, allowance)
    target = response_target
    if target is None:
        target = min(32768, allowance) if profile == 'coding' else min(allowance, feasible)
    integer('response target', target, 1)
    if target > allowance:
        raise BudgetError('Response target exceeds the selected task allowance')
    limit = input_limit(context, target)
    trigger = limit - tool_growth
    # Installed into Pi's compaction domain (chars/4): converted so Pi compacts BEFORE history
    # reaches the clamp-domain boundary (floor buys >=1 token of slack against ceil effects).
    installed_trigger = max(0, math.floor(trigger / COMPACT_ESTIMATE_RATIO))
    if trigger < keep_recent + overhead + runway or trigger <= keep_recent + overhead:
        # The second clause is load-bearing only when runway == 0; intentional.
        raise BudgetError('Response/retention/tool-growth targets leave no compaction runway; '
                          'reduce target/history/growth or split the task')
    result = {
        'profile': profile, 'model': model['id'],
        'capacity': {key: model.get(key) for key in ('contextWindow', 'contextSource', 'contextManifest',
                    'servedMaxTokens', 'outputSource', 'outputCheckedAt')},
        'baselineAllowance': model['maxTokens'], 'responseAllowance': allowance,
        'allowanceEvidence': evidence, 'measuredGenerationMaximum': None,
        'responseTarget': target, 'toolGrowth': tool_growth, 'keepRecentTokens': keep_recent,
        'postCompactOverheadTokens': overhead, 'compactionRunwayTokens': runway,
        'maximumInputAfterTools': limit, 'compactAboveInputTokens': trigger,
        'installedCompactAboveInputTokens': installed_trigger,
        'compactionEstimateRatio': COMPACT_ESTIMATE_RATIO,
        'reserveTokens': context - installed_trigger,
        'summaryEnforcement': 'staged only; built-in summaries share selected model allowance',
        'activation': 'unchanged defaults' if profile == 'legacy' else
                      'planner only' if profile == 'summary' else 'explicit fresh process only',
    }
    if input_tokens is not None:
        integer('input tokens', input_tokens)
        projected = input_tokens + tool_growth
        if projected > limit:
            raise BudgetError('Estimated input plus prospective tool growth cannot meet response target; '
                              'compact/reduce input or split the task before requesting it')
        result['estimatedInputTokens'] = input_tokens
        result['projectedRequestBudget'] = request_budget(context, projected, allowance)
    return result


def launch_plans(policy, profile):
    """Return supported per-model private settings; never launch a staged summary profile."""
    if profile == 'summary':
        raise BudgetError('Summary profile is planner-only: Pi has no separate summary maxTokens setting')
    if profile == 'legacy':
        return []
    return [plan(model, profile) for model in policy['models']]


def summary_policy(model_ids, requested=SUMMARY_CEILING):
    """Launcher-owned summary policy mirroring the staged extension's parsePolicy; opt-in only."""
    if type(requested) is not int or not 1 <= requested <= SUMMARY_CEILING:
        raise BudgetError('Summary budget must be an integer of 1..' + str(SUMMARY_CEILING) + ' tokens per request')
    ids = []
    for identifier in model_ids:
        if not isinstance(identifier, str) or not re.fullmatch(r'[a-z0-9][a-z0-9._:-]*', identifier) \
                or identifier.endswith(':cloud'):
            raise BudgetError('Summary policy accepts only hosted model IDs')
        ids.append(identifier)
    if not ids:
        raise BudgetError('Summary policy requires at least one hosted model')
    return {'version': 1, 'modelIds': ids, 'maxTokens': requested, 'timeoutMs': 120000,
            'branchReserveTokens': max(requested, 16384)}


def extract_launch(args):
    """Consume only explicit launcher options; leave values and messages, including --, intact."""
    safe = []
    profile = 'legacy'
    summary = None
    seen_profile = False
    seen_summary = False
    index = 0
    # Skip option values so a system prompt or a message cannot select policy accidentally.
    value_flags = {'--cloud-reasoning', '--cloud-summary', '--model', '--provider', '--models', '--extension', '-e',
                   '--mode', '--session', '--session-id', '--session-dir', '--name', '-n', '--tools', '-t',
                   '--exclude-tools', '-xt', '--system-prompt', '--append-system-prompt', '--thinking', '--tui-mode'}
    while index < len(args):
        arg = args[index]
        if arg == '--':
            safe.extend(args[index:])
            break
        if arg == '--cloud-summary' or arg.startswith('--cloud-summary='):
            if seen_summary:
                raise BudgetError('Pass --cloud-summary only once')
            seen_summary = True
            if arg == '--cloud-summary':
                index += 1
                if index == len(args):
                    raise BudgetError('Missing --cloud-summary value')
                raw = args[index]
            else:
                raw = arg.split('=', 1)[1]
            if raw == 'off':
                summary = None
            elif raw == 'on':
                summary = SUMMARY_CEILING
            else:
                try:
                    summary = int(raw)
                except ValueError:
                    raise BudgetError('--cloud-summary accepts off, on or a token count 1..'
                                      + str(SUMMARY_CEILING)) from None
        elif arg == '--cloud-profile' or arg.startswith('--cloud-profile='):
            if seen_profile:
                raise BudgetError('Pass --cloud-profile only once')
            seen_profile = True
            if arg == '--cloud-profile':
                index += 1
                if index == len(args):
                    raise BudgetError('Missing --cloud-profile value')
                profile = args[index]
            else:
                profile = arg.split('=', 1)[1]
            if profile not in PROFILES:
                raise BudgetError('Unknown cloud profile; choose ' + ', '.join(PROFILES))
        else:
            safe.append(arg)
            if arg in value_flags and index + 1 < len(args):
                index += 1
                safe.append(args[index])
        index += 1
    if summary is not None and not 1 <= summary <= SUMMARY_CEILING:
        raise BudgetError('--cloud-summary token count must be 1..' + str(SUMMARY_CEILING))
    return profile, summary, safe


def extract_profile(args):
    """Compatibility view of extract_launch for callers that only need the profile."""
    profile, _summary, safe = extract_launch(args)
    return profile, safe
