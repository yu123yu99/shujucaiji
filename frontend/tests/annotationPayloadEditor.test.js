import assert from 'node:assert/strict';
import { existsSync } from 'node:fs';
import test from 'node:test';

const modulePath = new URL('../src/utils/annotationPayload.js', import.meta.url);

test('annotation payload utilities support config-driven field controls', async () => {
  assert.ok(
    existsSync(modulePath),
    'annotation payload utility module should exist'
  );
  const {
    buildTemplatePayload,
    formatPayloadFieldValue,
    parsePayloadFieldValue,
    parsePayloadObject,
    validateTemplatePayload
  } = await import(modulePath.href);

  const template = {
    payload_template: {
      intent: '',
      tags: [],
      objects: []
    },
    required_payload_fields: ['intent'],
    fields: [
      { key: 'intent', label: '意图', control: 'text', placeholder: '' },
      { key: 'tags', label: '标签', control: 'tags', placeholder: '' },
      { key: 'objects', label: '对象', control: 'json', placeholder: '' }
    ]
  };

  assert.deepEqual(buildTemplatePayload(template), {
    intent: '',
    tags: [],
    objects: []
  });
  assert.equal(formatPayloadFieldValue(['alpha', 'beta'], 'tags'), 'alpha\nbeta');
  assert.deepEqual(
    parsePayloadFieldValue('alpha, beta\nalpha', 'tags'),
    ['alpha', 'beta']
  );
  assert.deepEqual(
    parsePayloadFieldValue('[{"x": 1}]', 'json'),
    [{ x: 1 }]
  );
  assert.throws(
    () => parsePayloadFieldValue('[invalid]', 'json'),
    /必须是有效的 JSON/
  );
  assert.deepEqual(parsePayloadObject('{"intent":"search"}'), { intent: 'search' });
  assert.throws(() => parsePayloadObject('[]'), /必须是 JSON 对象/);
  assert.deepEqual(
    validateTemplatePayload(template, { intent: '', tags: [], objects: [] }),
    ['“意图”不能为空。']
  );
  assert.deepEqual(
    validateTemplatePayload(template, { intent: 'search', tags: [], objects: [] }),
    []
  );
});
