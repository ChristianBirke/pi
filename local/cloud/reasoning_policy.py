"""Explicit GPT-OSS effort policy; no inferred controls for other hosted models."""

ELIGIBLE = ('gpt-oss:20b', 'gpt-oss:120b')
LEVELS = ('low', 'medium', 'high')
LEVEL_MAP = {'off': None, 'minimal': None, 'low': 'low', 'medium': 'medium',
             'high': 'high', 'xhigh': None, 'max': None}


class ReasoningError(ValueError):
    """An invalid explicit reasoning choice, safe to show before key lookup."""


def validate(policy, level):
    if level is None:
        return
    if level not in LEVELS:
        raise ReasoningError('Choose --cloud-reasoning low|medium|high')
    if not set(ELIGIBLE) <= {model['id'] for model in policy['models']}:
        raise ReasoningError('GPT-OSS reasoning requires both exact eligible models in the saved catalog')


def extract(args):
    """Consume one explicit effort, preserving Pi option values and messages after --."""
    values = {'--model', '--provider', '--models', '--extension', '-e', '--mode', '--session',
              '--session-id', '--session-dir', '--name', '-n', '--tools', '-t', '--exclude-tools',
              '-xt', '--system-prompt', '--append-system-prompt', '--thinking', '--tui-mode'}
    level = None
    safe = []
    thinking = False
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == '--':
            safe.extend(args[index:])
            break
        if arg == '--cloud-reasoning' or arg.startswith('--cloud-reasoning='):
            if level is not None:
                raise ReasoningError('Pass --cloud-reasoning only once')
            if arg == '--cloud-reasoning':
                index += 1
                if index == len(args):
                    raise ReasoningError('Missing --cloud-reasoning value')
                level = args[index]
            else:
                level = arg.split('=', 1)[1]
            if level not in LEVELS:
                raise ReasoningError('Choose --cloud-reasoning low|medium|high')
        else:
            safe.append(arg)
            thinking |= arg == '--thinking'
            if arg in values and index + 1 < len(args):
                index += 1
                safe.append(args[index])
        index += 1
    if level is not None and thinking:
        raise ReasoningError('Use --cloud-reasoning alone; --thinking can override the deliberate startup choice')
    return level, safe


def apply_models(config, policy, level):
    validate(policy, level)
    if level is None:
        return config
    for model in config['providers']['ollama-cloud']['models']:
        if model['id'] in ELIGIBLE:
            model.update(reasoning=True, thinkingLevelMap=dict(LEVEL_MAP),
                         compat={'supportsReasoningEffort': True, 'thinkingFormat': 'openai'})
            # The fixed launcher owns sampling; never merge a competing think/effort override.
            del model['samplingParams']
    return config


def apply_settings(settings, policy, level):
    validate(policy, level)
    if level is not None:
        settings['modelThinkingLevels'] = {'ollama-cloud/' + model: level for model in ELIGIBLE}
    return settings


def report(policy, level, startup_model):
    validate(policy, level)
    if level is not None and startup_model not in ELIGIBLE:
        raise ReasoningError('--cloud-reasoning requires --model gpt-oss:20b or gpt-oss:120b at startup')
    return {'requestedLevel': level, 'startupModel': startup_model,
            'expectedFreshLevel': level if level is not None else 'off',
            'effectiveLevel': None, 'effectiveLevelSource': 'read RPC get_state after startup/switch/restore',
            'models': [{'model': model['id'], 'enabled': level is not None and model['id'] in ELIGIBLE,
                        'support': 'documented; hosted semantics untested' if model['id'] in ELIGIBLE
                                   else 'unknown; baseline unchanged'} for model in policy['models']],
            'restoredState': 'Pi may override defaults and clamp unsupported levels; Off/Minimal to Low, Xhigh/Max to High',
            'budget': 'shared completion allowance; reasoning reduces room for visible answers; no separate cap'}
