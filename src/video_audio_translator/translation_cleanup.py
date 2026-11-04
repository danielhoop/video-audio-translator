"""Ordered, configurable cleanup of model output, retaining the unmodified text."""

import copy
import re


class TranslationCleanup:
    def __init__(self, configuration):
        if not isinstance(configuration, dict) or set(configuration) - {'fixed', 'regex'}:
            raise ValueError('translation-cleanup must be an object containing fixed and/or regex arrays.')
        self.configuration = copy.deepcopy(configuration)
        self.fixed, self.regex = [], []
        for kind in ('fixed', 'regex'):
            entries = configuration.get(kind, [])
            if not isinstance(entries, list):
                raise ValueError(f'translation-cleanup.{kind} must be an array.')
            for index, entry in enumerate(entries, 1):
                label = f'translation-cleanup.{kind}[{index}]'
                if (not isinstance(entry, dict) or not {'search', 'replace'} <= set(entry) or set(entry) - {'search', 'replace', 'language'}
                        or not isinstance(entry['search'], str) or not entry['search']
                        or not isinstance(entry['replace'], str)):
                    raise ValueError(f'{label} must contain a nonempty search string and a replace string.')
                language = entry.get('language')
                if language not in (None, ''):
                    from .models import normalize_language
                    if not isinstance(language, str) or normalize_language(language) != language:
                        raise ValueError(f'{label}.language must be a normalized language code or empty for all languages.')
                language = language or None
                if kind == 'fixed':
                    self.fixed.append((entry['search'], entry['replace'], language))
                else:
                    try:
                        pattern = re.compile(entry['search'])
                        pattern.sub(entry['replace'], '')  # Validate replacement backreferences too.
                    except (re.error, IndexError) as error:
                        raise ValueError(f'{label}: {error}') from error
                    self.regex.append((pattern, entry['replace'], language))

    @classmethod
    def from_config(cls, config_path=None):
        from .backend_registry import read_config
        return cls(read_config(config_path).get('translation-cleanup', {}))

    def apply(self, text, language=None):
        if not isinstance(text, str) or not text.strip():
            raise ValueError('Translation model output must be nonempty text.')
        for search, replacement, rule_language in self.fixed:
            if rule_language is not None and rule_language != language:
                continue
            text = text.replace(search, replacement)
        for pattern, replacement, rule_language in self.regex:
            if rule_language is not None and rule_language != language:
                continue
            text = pattern.sub(replacement, text)
        if not text.strip():
            raise ValueError('Translation cleanup produced empty text. Review translation-cleanup rules.')
        return text

    def segments(self, segments, language=None):
        result = []
        for original in segments:
            segment = dict(original)
            if not segment.get('translation_skipped'):
                raw = segment['text']
                segment['text'] = self.apply(raw, language or segment.get('language'))
                if raw != segment['text']:
                    segment['translation_model_text'] = raw
                else:
                    segment.pop('translation_model_text', None)
            elif segment.get('translation_model_text') == segment['text']:
                segment.pop('translation_model_text', None)
            result.append(segment)
        return result

