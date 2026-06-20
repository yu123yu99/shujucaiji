const collectDefault = schema => {
  if (!schema || typeof schema !== 'object') return undefined;
  if (Object.hasOwn(schema, 'default')) return structuredClone(schema.default);
  if (schema.type !== 'object') return undefined;

  const defaults = {};
  Object.entries(schema.properties || {}).forEach(([name, childSchema]) => {
    const childDefault = collectDefault(childSchema);
    if (childDefault !== undefined) defaults[name] = childDefault;
  });
  return Object.keys(defaults).length > 0 ? defaults : undefined;
};


export function buildOperatorParameterDefaults(schema) {
  const defaults = collectDefault(schema);
  return defaults && typeof defaults === 'object' && !Array.isArray(defaults)
    ? defaults
    : {};
}
