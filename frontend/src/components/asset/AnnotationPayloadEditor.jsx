import { useEffect, useMemo, useState } from 'react';
import { Braces, ListTree } from 'lucide-react';

import {
  buildTemplatePayload,
  formatPayloadFieldValue,
  parsePayloadFieldValue,
  parsePayloadObject,
  validateTemplatePayload
} from '../../utils/annotationPayload';


const payloadToText = payload => JSON.stringify(payload, null, 2);
const EMPTY_FIELDS = [];

const parsePayloadResult = value => {
  try {
    return { payload: parsePayloadObject(value), error: '' };
  } catch (error) {
    return { payload: null, error: error.message };
  }
};

export default function AnnotationPayloadEditor({
  template = null,
  value = '{}',
  onChange,
  onValidityChange
}) {
  const fields = Array.isArray(template?.fields) ? template.fields : EMPTY_FIELDS;
  const [mode, setMode] = useState(fields.length > 0 ? 'form' : 'json');
  const [fieldDrafts, setFieldDrafts] = useState({});
  const [fieldErrors, setFieldErrors] = useState({});
  const parsedResult = useMemo(() => parsePayloadResult(value), [value]);
  const requiredErrors = useMemo(
    () => parsedResult.payload
      ? validateTemplatePayload(template, parsedResult.payload)
      : [],
    [parsedResult.payload, template]
  );
  const fieldErrorMessages = Object.values(fieldErrors).filter(Boolean);
  const validationMessage = (
    parsedResult.error
    || fieldErrorMessages[0]
    || requiredErrors[0]
    || ''
  );
  const isValid = validationMessage.length === 0;

  useEffect(() => {
    const nextMode = fields.length > 0 ? 'form' : 'json';
    setMode(nextMode);
    setFieldErrors({});
  }, [fields.length, template?.annotation_type]);

  useEffect(() => {
    const payload = parsedResult.payload || buildTemplatePayload(template);
    setFieldDrafts(Object.fromEntries(fields.map(field => [
      field.key,
      formatPayloadFieldValue(payload[field.key], field.control)
    ])));
  }, [fields, parsedResult.payload, template]);

  useEffect(() => {
    onValidityChange?.(isValid, validationMessage);
  }, [isValid, onValidityChange, validationMessage]);

  const switchMode = nextMode => {
    if (nextMode === 'form' && !parsedResult.payload) return;
    setMode(nextMode);
  };

  const updateStructuredField = (field, rawValue) => {
    setFieldDrafts(previous => ({ ...previous, [field.key]: rawValue }));
    try {
      const nextValue = parsePayloadFieldValue(rawValue, field.control);
      const currentPayload = parsedResult.payload || buildTemplatePayload(template);
      onChange(payloadToText({ ...currentPayload, [field.key]: nextValue }));
      setFieldErrors(previous => ({ ...previous, [field.key]: '' }));
    } catch (error) {
      setFieldErrors(previous => ({ ...previous, [field.key]: error.message }));
    }
  };

  const renderFieldControl = field => {
    const fieldValue = fieldDrafts[field.key] ?? '';
    const commonProps = {
      id: `annotation-field-${field.key}`,
      value: fieldValue,
      placeholder: field.placeholder || '',
      onChange: event => updateStructuredField(field, event.target.value),
      'aria-invalid': Boolean(fieldErrors[field.key]),
      'aria-describedby': fieldErrors[field.key]
        ? `annotation-field-${field.key}-error`
        : undefined
    };

    if (field.control === 'select') {
      return (
        <select {...commonProps}>
          {(field.options || []).map(option => (
            <option key={option.value} value={option.value}>{option.label || option.value}</option>
          ))}
        </select>
      );
    }
    if (['textarea', 'tags', 'json'].includes(field.control)) {
      return <textarea {...commonProps} rows={field.control === 'json' ? 5 : 3} spellCheck="false" />;
    }
    return <input {...commonProps} type="text" />;
  };

  return (
    <section className="annotation-payload-editor" aria-label="标注载荷编辑器">
      <div className="annotation-payload-mode-switch" aria-label="载荷编辑模式">
        <button
          type="button"
          className={mode === 'form' ? 'is-active' : ''}
          onClick={() => switchMode('form')}
          disabled={fields.length === 0 || !parsedResult.payload}
          aria-pressed={mode === 'form'}
        >
          <ListTree size={14} aria-hidden="true" />
          结构化表单
        </button>
        <button
          type="button"
          className={mode === 'json' ? 'is-active' : ''}
          onClick={() => switchMode('json')}
          aria-pressed={mode === 'json'}
        >
          <Braces size={14} aria-hidden="true" />
          JSON 模式
        </button>
      </div>

      {mode === 'form' ? (
        <div className="annotation-payload-fields">
          {fields.map(field => {
            const required = (template?.required_payload_fields || []).includes(field.key);
            return (
              <label
                className={`annotation-payload-field is-${field.control}`}
                key={field.key}
                htmlFor={`annotation-field-${field.key}`}
              >
                <span>
                  {field.label || field.key}
                  {required && <em>必填</em>}
                </span>
                {renderFieldControl(field)}
                {fieldErrors[field.key] && (
                  <small id={`annotation-field-${field.key}-error`} role="alert">
                    {fieldErrors[field.key]}
                  </small>
                )}
              </label>
            );
          })}
        </div>
      ) : (
        <label className="annotation-payload-raw">
          <span>完整 JSON 载荷</span>
          <textarea
            value={value}
            onChange={event => onChange(event.target.value)}
            rows={10}
            spellCheck="false"
            aria-invalid={Boolean(parsedResult.error)}
          />
        </label>
      )}

      {validationMessage && (
        <div className="annotation-payload-error" role="alert">
          {validationMessage}
        </div>
      )}
    </section>
  );
}
