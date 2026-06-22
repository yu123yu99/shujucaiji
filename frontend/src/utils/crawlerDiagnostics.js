export function buildCrawlerFailureSummary(diagnostics) {
  if (!diagnostics || diagnostics.status === 'success' || !diagnostics.reason_code) {
    return null;
  }

  return {
    code: diagnostics.reason_code,
    label: diagnostics.reason_label || diagnostics.reason_code,
    nextAction: diagnostics.next_action || '',
    eventCount: Array.isArray(diagnostics.failure_events)
      ? diagnostics.failure_events.length
      : 0,
    qualityFilteredCount: Number.isFinite(Number(diagnostics.quality_filtered_count))
      ? Number(diagnostics.quality_filtered_count)
      : 0
  };
}
