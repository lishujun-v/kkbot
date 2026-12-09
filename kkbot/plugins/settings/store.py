"""Local provider settings, kept separate from agent execution and HTTP transport."""
from ...config_io import read_mapping, yaml_text
import json
import os
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlsplit

DEFAULTS = {'openai': 'https://api.openai.com/v1', 'anthropic': 'https://api.anthropic.com/v1'}
MAX_BACKGROUND_BYTES = 20 * 1024 * 1024
SURFACE_TRANSPARENCY_DEFAULTS = {
    'sidebar_transparency': 50,
    'process_transparency': 50,
    'composer_transparency': 50,
    'other_transparency': 40,
    'surface_transparency': 50,
}


class SettingsStore:
    def __init__(self, path: Path):
        self.path = path

    def _read_profiles_data(self):
        return read_mapping(self.path) if self.path.exists() else {'providers': [], 'models': []}

    @staticmethod
    def _resolve_profile(profile, data):
        provider = next((p for p in data['providers'] if p['name'] == profile['provider']), None)
        if provider is None:
            raise ValueError('模型关联的服务商不存在，请检查配置')
        return {**profile, 'provider_id': provider['name'], 'provider': provider['protocol'],
                'base_url': provider['base_url'], 'api_key': provider['api_key']}

    def ui_preferences(self):
        path = self.path.parent / 'ui.yaml'
        data = read_mapping(path) if path.exists() else {}
        return {'send_key': data.get('send_key') if data.get('send_key') in ('enter', 'mod-enter') else 'enter',
                'theme': data.get('theme') if data.get('theme') in ('light', 'dark', 'system') else 'system',
                'background_enabled': data.get('background_enabled') is True,
                'background_image': data.get('background_image', ''),
                'background_blur': data.get('background_blur', 0),
                'background_opacity': data.get('background_opacity', 30),
                **{key: data.get(key, default) for key, default in SURFACE_TRANSPARENCY_DEFAULTS.items()},
                'surface_transparency': data.get('surface_transparency', data.get('sidebar_transparency', 50))}

    def save_ui_preferences(self, value):
        if not isinstance(value, dict) or set(value) - ({'send_key', 'theme', 'background_enabled', 'background_image', 'background_blur', 'background_opacity'} | SURFACE_TRANSPARENCY_DEFAULTS.keys()):
            raise ValueError('通用设置格式无效')
        data = {**self.ui_preferences(), **value}
        image = data['background_image']
        if isinstance(image, str) and image.startswith('data:image/') and ',' in image:
            encoded = image.split(',', 1)[1]
            padding = len(encoded) - len(encoded.rstrip('='))
            if len(encoded) * 3 // 4 - padding > MAX_BACKGROUND_BYTES:
                raise ValueError('背景图片不能超过 20 MB')
        if (data['send_key'] not in ('enter', 'mod-enter') or data['theme'] not in ('light', 'dark', 'system')
                or type(data['background_enabled']) is not bool or not isinstance(image, str)
                or (image and not image.startswith(('data:image/png;base64,', 'data:image/jpeg;base64,', 'data:image/webp;base64,', 'data:image/gif;base64,')))
                or type(data['background_blur']) is not int or not 0 <= data['background_blur'] <= 30
                or type(data['background_opacity']) is not int or not 0 <= data['background_opacity'] <= 100
                or any(type(data[key]) is not int or not 0 <= data[key] <= 100 for key in SURFACE_TRANSPARENCY_DEFAULTS)):
            raise ValueError('通用设置格式无效')
        path = self.path.parent / 'ui.yaml'
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=path.parent, prefix='.ui-')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as file:
                file.write(yaml_text(data))
            os.replace(name, path)
        finally:
            if os.path.exists(name):
                os.unlink(name)
        return self.ui_preferences()

    def load(self):
        data = self._read_profiles_data()
        default = next((p for p in data['models'] if p.get('default')), None)
        if default:
            return self._resolve_profile(default, data)
        return {'provider': 'openai', 'model': '', 'base_url': DEFAULTS['openai'], 'api_key': ''}

    def providers(self):
        data = self._read_profiles_data()
        return {'providers': [{'id': p['name'], 'name': p['name'], 'provider': p['protocol'],
                               'base_url': p['base_url'], 'has_api_key': bool(p.get('api_key'))} for p in data['providers']]}

    def save_provider(self, value):
        if not isinstance(value, dict) or set(value) - {'id', 'name', 'provider', 'base_url', 'api_key'}:
            raise ValueError('服务商配置格式无效')
        data = self._read_profiles_data()
        ident = value.get('id')
        previous = next((p for p in data['providers'] if p['name'] == ident), None)
        if ident and previous is None:
            raise ValueError('服务商不存在')
        name, protocol, url, key = (value.get(k, '') for k in ('name', 'provider', 'base_url', 'api_key'))
        if not all(isinstance(x, str) for x in (name, protocol, url, key)) or protocol not in DEFAULTS:
            raise ValueError('服务商配置格式无效')
        name, url, key = name.strip(), url.strip().rstrip('/'), key.strip()
        parsed = urlsplit(url)
        if not name or len(name) > 100 or parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError('请填写有效的服务商名称和 Base URL')
        if any(p['name'] == name and p is not previous for p in data['providers']):
            raise ValueError('服务商名称已存在')
        if not key and previous and previous['protocol'] == protocol:
            key = previous.get('api_key', '')
        if not key:
            raise ValueError('请填写 API Key')
        provider = {'name': name, 'protocol': protocol, 'base_url': url, 'api_key': key}
        if previous:
            data['providers'][data['providers'].index(previous)] = provider
            for model in data['models']:
                if model['provider'] == ident:
                    model['provider'] = name
        else:
            data['providers'].append(provider)
        self._write_profiles(data)
        return self.providers()

    def delete_provider(self, ident):
        data = self._read_profiles_data()
        if any(p['provider'] == ident for p in data['models']):
            raise ValueError('请先删除该服务商下的模型')
        if not any(p['name'] == ident for p in data['providers']):
            raise ValueError('服务商不存在')
        data['providers'] = [p for p in data['providers'] if p['name'] != ident]
        self._write_profiles(data)
        return self.providers()

    def _write_profiles(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=self.path.parent, prefix='.settings-')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as file:
                file.write(yaml_text(data) if self.path.suffix != '.json' else json.dumps(data, ensure_ascii=False))
            os.replace(name, self.path)
        finally:
            if os.path.exists(name): os.unlink(name)

    def profiles(self):
        data = self._read_profiles_data()
        profiles = [self._resolve_profile(p, data) for p in data['models']]
        active = next((p['id'] for p in data['models'] if p.get('default')), None)
        fields = ('id', 'provider', 'model', 'base_url', 'provider_id', 'context_window',
                  'max_tokens', 'thinking_token_budget', 'temperature', 'vision')
        return {'profiles': [{k: p.get(k) for k in fields} | {'has_api_key': bool(p.get('api_key'))}
                             for p in profiles], 'active_profile': active}

    def select(self, profile_id):
        data = self._read_profiles_data()
        for profile in data['models']:
            if profile['id'] == profile_id or (profile_id is None and profile.get('default')):
                return self._resolve_profile(profile, data)
        raise ValueError('所选模型不存在，请刷新模型列表')

    def change_profiles(self, profile_id, *, delete=False):
        if not isinstance(profile_id, str):
            raise ValueError('模型标识无效')
        data = self._read_profiles_data()
        selected = next((p for p in data['models'] if p['id'] == profile_id), None)
        if selected is None:
            raise ValueError('所选模型不存在，请刷新模型列表')
        if delete:
            data['models'].remove(selected)
            if selected.get('default') and data['models']:
                data['models'][0]['default'] = True
        else:
            for model in data['models']:
                model['default'] = model['id'] == profile_id
        self._write_profiles(data)
        return self.profiles()

    def save_profile(self, value):
        if not isinstance(value, dict) or set(value) - {'id', 'provider_id', 'model', 'context_window', 'max_tokens', 'thinking_token_budget', 'temperature', 'vision'}:
            raise ValueError('配置格式无效')
        profile_id = value.get('id')
        if profile_id is not None and not isinstance(profile_id, str):
            raise ValueError('模型标识无效')
        data = self._read_profiles_data()
        previous = next((p for p in data['models'] if p['id'] == profile_id), None)
        if profile_id and previous is None:
            raise ValueError('所选模型不存在，请刷新模型列表')
        provider = value.get('provider_id')
        service = next((p for p in data['providers'] if p['name'] == provider), None)
        if service is None:
            raise ValueError('所选服务商不存在')
        params = {}
        for field, low, high in (('context_window', 256, 10000000), ('max_tokens', 1, 1000000), ('temperature', 0, 2)):
            number = value.get(field)
            if number is not None:
                if isinstance(number, bool) or not isinstance(number, (int, float)) or not low <= number <= high or (field != 'temperature' and not isinstance(number, int)):
                    raise ValueError(f'{field} 参数无效')
                params[field] = number
        budget = value.get('thinking_token_budget')
        if 'thinking_token_budget' not in value and previous and service['protocol'] == 'openai':
            budget = previous.get('thinking_token_budget')
            if type(budget) is int and budget >= params.get('max_tokens', float('inf')):
                # The current form edits output limits independently of the legacy budget.
                budget = None
        if budget is not None:
            if service['protocol'] != 'openai':
                raise ValueError('思考预算仅可用于支持该参数的 OpenAI 兼容服务')
            if type(budget) is not int or not 1 <= budget <= 1000000:
                raise ValueError('思考预算必须是 1 到 1000000 之间的整数')
            if 'max_tokens' in params and budget >= params['max_tokens']:
                raise ValueError('思考预算必须小于最大输出，以便为回复和工具调用留出空间')
            params['thinking_token_budget'] = budget
        vision = value.get('vision', previous.get('vision', False) if previous else False)
        if type(vision) is not bool:
            raise ValueError('图片输入配置无效')
        model = value.get('model')
        if not isinstance(model, str) or not model.strip() or len(model.strip()) > 200:
            raise ValueError('请填写有效的模型名称')
        model = model.strip()
        if any(p is not previous and p['provider'] == provider and p['model'] == model for p in data['models']):
            raise ValueError('该服务商下已存在同名模型')
        profile = {'id': profile_id or uuid.uuid4().hex, 'provider': provider, 'model': model,
                   'default': previous.get('default', False) if previous else not data['models'], 'vision': vision, **params}
        if previous:
            data['models'][data['models'].index(previous)] = profile
        else:
            data['models'].append(profile)
        self._write_profiles(data)
        return self.profiles()
