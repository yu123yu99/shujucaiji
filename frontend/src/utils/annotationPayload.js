const isObject = value => Boolean(value) && !Array.isArray(value) && typeof value === 'object';

const cloneJsonValue = value => JSON.parse(JSON.stringify(value));

const isEmptyValue = value => {
  if (value === null || value === undefined) return true;
  if (typeof value === 'string') return value.trim().length === 0;
  if (Array.isArray(value)) return value.length === 0;
  if (isObject(value)) return Object.keys(value).length === 0;
  return false;
};

export const buildTemplatePayload = template => cloneJsonValue(
  isObject(template?.payload_template) ? template.payload_template : {}
);

export const parsePayloadObject = (value, fieldLabel = '标注载荷') => {
  let parsed;
  try {
    parsed = JSON.parse(value || '{}');
  } catch {
    throw new Error(`${fieldLabel}必须是有效的 JSON。`);
  }
  if (!isObject(parsed)) {
    throw new Error(`${fieldLabel}必须是 JSON 对象。`);
  }
  return parsed;
};

export const formatPayloadFieldValue = (value, control) => {
  if (control === 'tags') {
    return Array.isArray(value) ? value.join('\n') : '';
  }
  if (control === 'json') {
    return JSON.stringify(value ?? null, null, 2);
  }
  return value === null || value === undefined ? '' : String(value);
};

export const parsePayloadFieldValue = (value, control) => {
  if (control === 'tags') {
    const items = String(value || '')
      .split(/[\n,，]/)
      .map(item => item.trim())
      .filter(Boolean);
    return [...new Set(items)];
  }
  if (control === 'json') {
    try {
      return JSON.parse(value);
    } catch {
      throw new Error('该字段必须是有效的 JSON。');
    }
  }
  return String(value ?? '');
};

export const validateTemplatePayload = (template, payload) => {
  if (!template || !isObject(payload)) return [];
  const fields = Array.isArray(template.fields) ? template.fields : [];
  const labels = new Map(fields.map(field => [field.key, field.label || field.key]));
  return (template.required_payload_fields || [])
    .filter(key => isEmptyValue(payload[key]))
    .map(key => `“${labels.get(key) || key}”不能为空。`);
};
