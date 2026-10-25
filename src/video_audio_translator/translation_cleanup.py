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
                if (not isinstance(entry, dict) or set(entry) != {'search', 'replace'}
                        or not isinstance(entry['search'], str) or not entry['search']
                        or not isinstance(entry['replace'], str)):
                    raise ValueError(f'{label} must contain a nonempty search string and a replace string.')
                if kind == 'fixed':
                    self.fixed.append((entry['search'], entry['replace']))
                else:
                    try:
                        pattern = re.compile(entry['search'])
                        pattern.sub(entry['replace'], '')  # Validate replacement backreferences too.
                    except (re.error, IndexError) as error:
                        raise ValueError(f'{label}: {error}') from error
                    self.regex.append((pattern, entry['replace']))

    @classmethod
    def from_config(cls, config_path=None):
        from .backend_registry import read_config
        return cls(read_config(config_path).get('translation-cleanup', {}))

    def apply(self, text):
        if not isinstance(text, str) or not text.strip():
            raise ValueError('Translation model output must be nonempty text.')
        for search, replacement in self.fixed:
            text = text.replace(search, replacement)
        for pattern, replacement in self.regex:
            text = pattern.sub(replacement, text)
        if not text.strip():
            raise ValueError('Translation cleanup produced empty text. Review translation-cleanup rules.')
        return text

    def segments(self, segments):
        return [dict(segment) if segment.get('translation_skipped') else
                dict(segment, translation_model_text=segment['text'], text=self.apply(segment['text']))
                for segment in segments]
