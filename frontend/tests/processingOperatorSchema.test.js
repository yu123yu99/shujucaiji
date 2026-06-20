import assert from 'node:assert/strict';
import test from 'node:test';


test('builds nested parameter defaults from an operator schema', async () => {
  const { buildOperatorParameterDefaults } = await import(
    '../src/utils/processingOperatorSchema.js'
  );

  assert.deepEqual(
    buildOperatorParameterDefaults({
      type: 'object',
      properties: {
        strength: { type: 'number', default: 0.25 },
        options: {
          type: 'object',
          properties: {
            language: { type: 'string', default: 'zh' }
          }
        },
        ignored: { type: 'string' }
      }
    }),
    {
      strength: 0.25,
      options: { language: 'zh' }
    }
  );
});
