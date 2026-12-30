import React, { useState, useEffect } from 'react';
import client from '../api/client';

const ConflictConsole = () => {
  const [conflicts, setConflicts] = useState([]);
  const [stats, setStats] = useState({
    total_conflicts: 0,
    pending_reviews: 0,
    critical_conflicts: 0,
    resolved_conflicts: 0,
    average_similarity: 0.0,
    average_confidence: 0.0
  });
  
  const [loading, setLoading] = useState(false);
  const [loadingStats, setLoadingStats] = useState(false);
  const [actionProcessing, setActionProcessing] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [successMsg, setSuccessMsg] = useState('');
  
  // Selection & Details Sidebar
  const [selectedConflict, setSelectedConflict] = useState(null);
  const [activeReview, setActiveReview] = useState(null);
  const [audits, setAudits] = useState([]);
  
  // Workflow form states
  const [comments, setComments] = useState('');
  const [decision, setDecision] = useState('CONFIRMED');
  const [customEditData, setCustomEditData] = useState('{\n  "notes": "Resolved discrepancy"\n}');
  
  // Search & Filter
  const [searchTerm, setSearchTerm] = useState('');
  const [severityFilter, setSeverityFilter] = useState('ALL');
  const [statusFilter, setStatusFilter] = useState('ALL');

  const fetchStats = async () => {
    setLoadingStats(true);
    try {
      const res = await client.get('conflicts/statistics/');
      if (res.data && res.data.success) {
        setStats(res.data.data);
      }
    } catch (err) {
      console.error(err);
    } finally {
      setLoadingStats(false);
    }
  };

  const fetchConflicts = async () => {
    setLoading(true);
    setErrorMsg('');
    try {
      const res = await client.get('conflicts/?limit=200');
      if (res.data && res.data.success) {
        setConflicts(res.data.data);
      }
    } catch (err) {
      setErrorMsg('Failed to load conflict registry entries.');
    } finally {
      setLoading(false);
    }
  };

  const triggerDetection = async () => {
    setActionProcessing(true);
    setErrorMsg('');
    setSuccessMsg('');
    try {
      const res = await client.post('conflicts/');
      if (res.data && res.data.success) {
        setSuccessMsg(`Detection pipeline completed! Processed ${res.data.data.processed_candidates} pairs, generated ${res.data.data.generated_conflicts} conflicts.`);
        fetchConflicts();
        fetchStats();
      }
    } catch (err) {
      setErrorMsg(err.response?.data?.errors?.[0] || 'Pipeline processing failed.');
    } finally {
      setActionProcessing(false);
    }
  };

  const selectConflict = async (conflict) => {
    setSelectedConflict(conflict);
    setActiveReview(null);
    setAudits([]);
    setComments('');
    setErrorMsg('');
    setSuccessMsg('');
    
    try {
      // Try to start/fetch review
      const res = await client.post(`conflicts/${conflict.conflict_id}/review/`, { action: "start" });
      if (res.data && res.data.success) {
        setActiveReview(res.data.data);
      }
    } catch (err) {
      console.error("Failed to start/fetch review context");
    }
  };

  const handleSubmitReview = async (statusType) => {
    if (!selectedConflict) return;
    setActionProcessing(true);
    setErrorMsg('');
    setSuccessMsg('');
    try {
      let currentReview = activeReview;
      if (!currentReview) {
        const startRes = await client.post(`conflicts/${selectedConflict.conflict_id}/review/`, { action: "start" });
        if (startRes.data && startRes.data.success) {
          currentReview = startRes.data.data;
        }
      }
      
      const reviewId = currentReview?.review_id;
      const res = await client.post(`conflicts/${selectedConflict.conflict_id}/review/`, {
        action: "submit",
        review_id: reviewId,
        decision: decision,
        status: statusType,
        comments: comments
      });
      
      if (res.data && res.data.success) {
        setSuccessMsg(`Review decision submitted: ${statusType}`);
        setActiveReview(res.data.data);
        if (statusType === 'REJECTED' || decision === 'FALSE_POSITIVE') {
          // Immediately remove rejected/false positive conflict from active view
          setConflicts(prev => prev.filter(c => c.conflict_id !== selectedConflict.conflict_id));
          setSelectedConflict(null);
          setSelectedPair(null);
        } else {
          const detailsRes = await client.get(`conflicts/${selectedConflict.conflict_id}/`);
          if (detailsRes.data && detailsRes.data.success) {
            setSelectedConflict(detailsRes.data.data);
          }
        }
        fetchConflicts();
        fetchStats();
      }
    } catch (err) {
      setErrorMsg(err.response?.data?.errors?.[0] || 'Submission failed.');
    } finally {
      setActionProcessing(false);
    }
  };

  const handleResolve = async (resolutionType) => {
    if (!selectedConflict) return;
    setActionProcessing(true);
    setErrorMsg('');
    setSuccessMsg('');
    
    let editPayload = null;
    if (resolutionType === 'MANUAL_EDIT') {
      try {
        editPayload = JSON.parse(customEditData);
      } catch (err) {
        setErrorMsg('Invalid custom edit JSON format.');
        setActionProcessing(false);
        return;
      }
    }
    
    try {
      let currentReview = activeReview;
      if (!currentReview) {
        const startRes = await client.post(`conflicts/${selectedConflict.conflict_id}/review/`, { action: "start" });
        if (startRes.data && startRes.data.success) {
          currentReview = startRes.data.data;
        }
      }

      const reviewId = currentReview?.review_id;
      const res = await client.post(`conflicts/${selectedConflict.conflict_id}/resolve/`, {
        review_id: reviewId,
        resolution: resolutionType,
        custom_edit_data: editPayload
      });
      
      if (res.data && res.data.success) {
        setSuccessMsg(`Conflict resolved successfully using: ${resolutionType}`);
        // Remove resolved conflict from active view immediately
        setConflicts(prev => prev.filter(c => c.conflict_id !== selectedConflict.conflict_id));
        setSelectedConflict(null);
        setSelectedPair(null);
        setActiveReview(null);
        fetchConflicts();
        fetchStats();
      }
    } catch (err) {
      setErrorMsg(err.response?.data?.errors?.[0] || 'Resolution action failed.');
    } finally {
      setActionProcessing(false);
    }
  };

  // Selected Pair state
  const [selectedPair, setSelectedPair] = useState(null);
  const [selectedConflictIndex, setSelectedConflictIndex] = useState(0);

  useEffect(() => {
    fetchConflicts();
    fetchStats();
  }, []);

  // Group conflicts by Document Pair (Source Document vs Target Document)
  const groupedPairs = React.useMemo(() => {
    const map = new Map();
    conflicts.forEach(c => {
      const srcTitle = c.source_title || 'Document A';
      const tgtTitle = c.target_title || 'Document B';
      const key = [srcTitle, tgtTitle].sort().join(' ___ ');
      
      if (!map.has(key)) {
        map.set(key, {
          pairKey: key,
          source_title: srcTitle,
          target_title: tgtTitle,
          conflicts: [],
          conflictTypes: new Set(),
          maxSimilarity: 0,
          maxConfidence: 0,
          criticalCount: 0,
          pendingCount: 0,
          status: 'NEW'
        });
      }
      
      const grp = map.get(key);
      grp.conflicts.push(c);
      grp.conflictTypes.add(c.conflict_type);
      if (c.overall_similarity > grp.maxSimilarity) grp.maxSimilarity = c.overall_similarity;
      if (c.confidence_score > grp.maxConfidence) grp.maxConfidence = c.confidence_score;
      if (c.severity === 'CRITICAL') grp.criticalCount += 1;
      if (c.status === 'REVIEW_PENDING' || c.status === 'NEW') grp.pendingCount += 1;
    });
    
    // Sort document pairs by highest similarity score descending
    return Array.from(map.values()).sort((a, b) => b.maxSimilarity - a.maxSimilarity);
  }, [conflicts]);

  // Filter logic across grouped pairs
  const filteredPairs = groupedPairs.filter(grp => {
    const matchesSearch = 
      grp.source_title?.toLowerCase().includes(searchTerm.toLowerCase()) ||
      grp.target_title?.toLowerCase().includes(searchTerm.toLowerCase()) ||
      Array.from(grp.conflictTypes).some(t => t.toLowerCase().includes(searchTerm.toLowerCase()));
      
    const matchesSeverity = severityFilter === 'ALL' || (severityFilter === 'CRITICAL' && grp.criticalCount > 0);
    const matchesStatus = statusFilter === 'ALL' || grp.conflicts.some(c => c.status === statusFilter);
    
    return matchesSearch && matchesSeverity && matchesStatus;
  });

  const selectPair = (pair, itemIndex = 0) => {
    setSelectedPair(pair);
    setSelectedConflictIndex(itemIndex);
    if (pair && pair.conflicts[itemIndex]) {
      selectConflict(pair.conflicts[itemIndex]);
    }
  };

  const parseFields = (text) => {
    if (!text) return {};
    const fields = {};
    const parts = text.split(/[\n|]/);
    parts.forEach(part => {
      const idx = part.indexOf(':');
      if (idx !== -1) {
        const k = part.substring(0, idx).trim();
        const v = part.substring(idx + 1).trim();
        if (k && v) {
          fields[k] = v;
        }
      }
    });
    return fields;
  };

  const renderTextDiffVisualizer = (srcText, tgtText) => {
    if (!srcText && !tgtText) return null;
    const linesSrc = (srcText || '').split('\n').map(l => l.trim()).filter(l => l.length > 0);
    const linesTgt = (tgtText || '').split('\n').map(l => l.trim()).filter(l => l.length > 0);

    const setTgt = new Set(linesTgt);
    const setSrc = new Set(linesSrc);

    const removed = linesSrc.filter(l => !setTgt.has(l));
    const added = linesTgt.filter(l => !setSrc.has(l));
    const shared = linesSrc.filter(l => setTgt.has(l));

    if (removed.length === 0 && added.length === 0) {
      return (
        <div className="alert alert-success font-monospace py-2 px-3 small border-0 card bg-success bg-opacity-10 text-success mb-3">
          ✓ Exact text content match across compared segments.
        </div>
      );
    }

    return (
      <div className="card border-0 shadow-sm mb-3 bg-white">
        <div className="card-header bg-dark text-white py-2 px-3 fw-bold small font-monospace d-flex justify-content-between align-items-center">
          <span>🔍 Detailed Text Line Differences</span>
          <span className="badge bg-warning text-dark font-monospace" style={{ fontSize: '0.65rem' }}>
            -{removed.length} Removed / +{added.length} Added / {shared.length} Shared
          </span>
        </div>
        <div className="card-body p-2 font-monospace" style={{ maxHeight: '250px', overflowY: 'auto', fontSize: '0.75rem', backgroundColor: '#1e1e1e', color: '#d4d4d4' }}>
          {removed.map((line, idx) => (
            <div key={`rem-${idx}`} style={{ backgroundColor: 'rgba(248, 81, 73, 0.25)', color: '#ff7b72', padding: '2px 8px', borderRadius: '3px', marginBottom: '2px' }}>
              <span className="user-select-none text-muted me-2" style={{ width: '20px', display: 'inline-block' }}>-</span>
              {line}
            </div>
          ))}
          {added.map((line, idx) => (
            <div key={`add-${idx}`} style={{ backgroundColor: 'rgba(46, 160, 67, 0.25)', color: '#7ee787', padding: '2px 8px', borderRadius: '3px', marginBottom: '2px' }}>
              <span className="user-select-none text-muted me-2" style={{ width: '20px', display: 'inline-block' }}>+</span>
              {line}
            </div>
          ))}
          {shared.map((line, idx) => (
            <div key={`sh-${idx}`} style={{ color: '#8b949e', padding: '2px 8px', marginBottom: '2px' }}>
              <span className="user-select-none text-muted me-2" style={{ width: '20px', display: 'inline-block' }}> </span>
              {line}
            </div>
          ))}
        </div>
      </div>
    );
  };

  const renderDiffTable = (sourceText, targetText) => {
    const srcFields = parseFields(sourceText);
    const tgtFields = parseFields(targetText);
    const allKeys = Array.from(new Set([...Object.keys(srcFields), ...Object.keys(tgtFields)]));
    
    // Mismatched fields
    const diffKeys = allKeys.filter(k => {
      const srcVal = srcFields[k] || '';
      const tgtVal = tgtFields[k] || '';
      return srcVal.toLowerCase() !== tgtVal.toLowerCase() && k.toLowerCase() !== 'entity type' && k.toLowerCase() !== 'record id';
    });

    if (diffKeys.length === 0) {
      return (
        <div className="alert alert-info py-2 px-3 small border-0 bg-light text-dark">
          No specific field differences found. Check original records.
        </div>
      );
    }

    return (
      <div className="table-responsive rounded border border-secondary mb-3 bg-white">
        <table className="table table-striped table-hover align-middle mb-0 text-dark small">
          <thead className="table-light">
            <tr>
              <th className="fw-bold">Field</th>
              <th className="text-danger fw-bold">Uploaded Record</th>
              <th className="text-success fw-bold">Current Record</th>
            </tr>
          </thead>
          <tbody>
            {diffKeys.map(k => (
              <tr key={k}>
                <td className="fw-bold text-dark font-monospace">{k}</td>
                <td className="text-danger font-monospace">{srcFields[k] || <span className="text-muted small">None</span>}</td>
                <td className="text-success font-monospace">{tgtFields[k] || <span className="text-muted small">None</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  };

  const renderEvidenceBreakdown = (conflict) => {
    const similarityPct = `${(conflict.overall_similarity * 100).toFixed(0)}%`;
    const matchScope = conflict.evidence?.match_scope || 'Full Content';
    
    const srcLocation = conflict.evidence?.source_provenance?.location_str 
      || conflict.evidence?.source_a_details?.location 
      || conflict.source_title;
    const tgtLocation = conflict.evidence?.target_provenance?.location_str 
      || conflict.evidence?.source_b_details?.location 
      || conflict.target_title;

    const isVersionUpdate = conflict.evidence?.is_version_update;
    const versionSummary = conflict.evidence?.version_change_summary;
    const variancePoints = conflict.evidence?.variance_points || [];

    const sim = conflict.overall_similarity;
    const src = conflict.source_record || {};
    const tgt = conflict.target_record || {};
    const keys = Array.from(new Set([...Object.keys(src), ...Object.keys(tgt)]));
    const recDiffCount = keys.filter(k => k !== 'notes' && String(src[k] ?? '').trim().toLowerCase() !== String(tgt[k] ?? '').trim().toLowerCase()).length;
    
    const hasConflictingFacts = (conflict.evidence?.conflicting_facts?.length || 0) > 0 || variancePoints.length > 0;
    const diffCount = variancePoints.length || recDiffCount || conflict.evidence?.conflicting_facts?.length || 0;

    let reviewDecision = '';
    let decisionBadge = '';
    let diffSummary = 'No material conflicts detected.';

    if (conflict.conflict_type === 'CONSISTENT') {
      reviewDecision = 'Information is consistent across documents. No material conflicts detected.';
      decisionBadge = 'CONSISTENT CONTENT';
      diffSummary = 'No material conflicts detected.';
    } else if (conflict.conflict_type === 'DUPLICATE') {
      reviewDecision = 'Exact or near-duplicate document record detected across repository sources.';
      decisionBadge = 'DUPLICATE RECORD';
      diffSummary = 'Duplicate content matched.';
    } else if (conflict.conflict_type === 'CONFLICTING') {
      const fieldNames = variancePoints.map(p => p.point_name).filter(Boolean).join(', ') || conflict.evidence?.property_differences?.join(', ');
      reviewDecision = `Material data discrepancies detected${fieldNames ? ' in [' + fieldNames + ']' : ''}. Review changed fields below.`;
      decisionBadge = 'CONFLICTING DATA';
      diffSummary = `${diffCount > 0 ? diffCount : 1} material difference(s) detected.`;
    } else if (sim < 0.40) {
      reviewDecision = 'No meaningful matching content detected.';
      decisionBadge = 'LOW SIMILARITY / UNRELATED';
      diffSummary = 'Unrelated content.';
    } else if (diffCount > 0 || hasConflictingFacts) {
      reviewDecision = 'Material differences were detected. Review the changed fields before approval.';
      decisionBadge = 'SIMILAR WITH MATERIAL DIFFERENCE';
      diffSummary = `${diffCount} difference(s) detected.`;
    } else {
      reviewDecision = 'Content is consistent across sources. Eligible for approval review.';
      decisionBadge = 'CONSISTENT CONTENT';
      diffSummary = 'No material conflicts detected.';
    }

    return (
      <div className="card border-primary bg-primary bg-opacity-10 mb-3 text-dark">
        <div className="card-body p-3">
          <div className="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-2">
            <h6 className="card-title fw-bold text-primary-emphasis mb-0" style={{ minWidth: 0 }}>Similarity Evidence Breakdown</h6>
            <span className="badge bg-primary font-monospace text-wrap text-start" style={{ fontSize: '0.72rem' }}>
              Similarity: {similarityPct} | Scope: {matchScope}
            </span>
          </div>

          {isVersionUpdate && (
            <div className="alert alert-warning border border-warning text-dark p-2 mb-2 small fw-semibold font-monospace">
              ℹ️ {versionSummary || "Version revision update detected between these compared files."}
            </div>
          )}
          
          <div className="mb-2">
            <strong className="text-primary small font-monospace d-block">📍 WHERE (File Format & Provenance):</strong>
            <div className="small text-secondary ps-2">
              <div>
                • <strong className="text-dark">Uploaded File:</strong> {srcLocation} 
                <span className="badge bg-secondary ms-2 font-monospace" style={{ fontSize: '0.65rem' }}>
                  {conflict.evidence?.source_provenance?.type || 'DOCUMENT'}
                </span>
              </div>
              <div>
                • <strong className="text-dark">Current File:</strong> {tgtLocation}
                <span className="badge bg-secondary ms-2 font-monospace" style={{ fontSize: '0.65rem' }}>
                  {conflict.evidence?.target_provenance?.type || 'DOCUMENT'}
                </span>
              </div>
            </div>
          </div>
          
          <div className="mb-2">
            <strong className="text-primary small font-monospace d-block">🔍 DIFFERENCES FOUND:</strong>
            <div className="small text-dark ps-2 fw-semibold mb-1">
              {diffSummary}
            </div>

            {variancePoints.length > 0 && (
              <div className="mt-2">
                <div className="small text-uppercase font-monospace fw-bold text-muted mb-1" style={{ fontSize: '0.7rem' }}>
                  Points of Variance ({variancePoints.length}):
                </div>
                <div className="d-flex flex-column gap-2">
                  {variancePoints.map((vp, i) => (
                    <div key={i} className="card bg-white border border-secondary p-2 rounded shadow-sm">
                      <div className="d-flex justify-content-between align-items-center mb-1">
                        <span className="fw-bold text-dark font-monospace small">{vp.point_name}</span>
                        <span className={`badge ${vp.variance_type?.includes('Version') ? 'bg-info text-dark' : 'bg-danger'} font-monospace`} style={{ fontSize: '0.65rem' }}>
                          {vp.variance_type}
                        </span>
                      </div>
                      <div className="row g-1 small font-monospace">
                        <div className="col-6">
                          <div className="text-muted" style={{ fontSize: '0.65rem' }}>Uploaded Value ({vp.source_a_location || 'Uploaded'})</div>
                          <div className="text-danger fw-bold text-break">{vp.source_a_value || 'None'}</div>
                        </div>
                        <div className="col-6">
                          <div className="text-muted" style={{ fontSize: '0.65rem' }}>Current Value ({vp.source_b_location || 'Current'})</div>
                          <div className="text-success fw-bold text-break">{vp.source_b_value || 'None'}</div>
                        </div>
                      </div>
                      {vp.impact_note && (
                        <div className="text-secondary mt-1 text-muted" style={{ fontSize: '0.65rem' }}>
                          {vp.impact_note}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
          
          <div className="mt-2">
            <strong className="text-primary small font-monospace d-block">💡 REVIEW DECISION ({decisionBadge}):</strong>
            <div className="small text-dark ps-2 fw-semibold text-primary-emphasis">
              "{reviewDecision}"
            </div>
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="container-fluid p-0 bg-light text-dark">
      <div className="d-flex justify-content-between align-items-center flex-wrap gap-3 mb-4 pb-3 border-bottom border-secondary">
        <div style={{ minWidth: 0 }}>
          <h3 className="fw-bold text-success mb-1">Check Data Similarity</h3>
          <p className="text-secondary small mb-0">Review and compare similarities between newly uploaded files and database records.</p>
        </div>
        <button 
          className="btn btn-success py-2 px-4 fw-bold font-monospace flex-shrink-0 text-nowrap"
          onClick={triggerDetection}
          disabled={actionProcessing}
        >
          {actionProcessing ? (
            <>
              <span className="spinner-border spinner-border-sm me-2"></span>
              Scanning...
            </>
          ) : 'Scan for Similarities'}
        </button>
      </div>

      {errorMsg && <div className="alert alert-danger font-monospace py-2 px-3 small border-0 card bg-danger bg-opacity-10 text-danger mb-3">{errorMsg}</div>}
      {successMsg && <div className="alert alert-success font-monospace py-2 px-3 small border-0 card bg-success bg-opacity-10 text-success mb-3">{successMsg}</div>}

      {/* Analytics statistics cards grid */}
      <div className="row g-3 mb-4">
        <div className="col-6 col-md-4 col-lg-2">
          <div className="card border-0 shadow-sm p-3 text-center text-md-start h-100 bg-white">
            <span className="text-secondary small font-monospace">Total Similarities</span>
            <h3 className="fw-bold text-dark mb-0 mt-1">{stats.total_conflicts}</h3>
          </div>
        </div>
        <div className="col-6 col-md-4 col-lg-2">
          <div className="card border-0 shadow-sm p-3 text-center text-md-start h-100 bg-white" style={{ borderLeft: '3px solid #ffc107' }}>
            <span className="text-warning small font-monospace">Needs Review</span>
            <h3 className="fw-bold text-dark mb-0 mt-1">{stats.pending_reviews}</h3>
          </div>
        </div>
        <div className="col-6 col-md-4 col-lg-2">
          <div className="card border-0 shadow-sm p-3 text-center text-md-start h-100 bg-white" style={{ borderLeft: '3px solid #dc3545' }}>
            <span className="text-danger small font-monospace">High Priority</span>
            <h3 className="fw-bold text-dark mb-0 mt-1">{stats.critical_conflicts}</h3>
          </div>
        </div>
        <div className="col-6 col-md-4 col-lg-2">
          <div className="card border-0 shadow-sm p-3 text-center text-md-start h-100 bg-white" style={{ borderLeft: '3px solid #198754' }}>
            <span className="text-success small font-monospace">Verified</span>
            <h3 className="fw-bold text-dark mb-0 mt-1">{stats.resolved_conflicts}</h3>
          </div>
        </div>
        <div className="col-6 col-md-4 col-lg-2">
          <div className="card border-0 shadow-sm p-3 text-center text-md-start h-100 bg-white">
            <span className="text-secondary small font-monospace">Match Similarity</span>
            <h3 className="fw-bold text-dark mb-0 mt-1">{(stats.average_similarity * 100).toFixed(1)}%</h3>
          </div>
        </div>
        <div className="col-6 col-md-4 col-lg-2">
          <div className="card border-0 shadow-sm p-3 text-center text-md-start h-100 bg-white">
            <span className="text-secondary small font-monospace">Confidence Scale</span>
            <h3 className="fw-bold text-dark mb-0 mt-1">{(stats.average_confidence * 100).toFixed(1)}%</h3>
          </div>
        </div>
      </div>

      <div className="row g-4">
        {/* Registry Table List Column */}
        <div className="col-12 col-lg-7">
          <div className="card border-0 shadow-sm p-4 bg-white text-dark">
            <h5 className="fw-bold text-dark mb-3">Detected Similarities</h5>

            {/* Filters */}
            <div className="row g-2 mb-3">
              <div className="col-12 col-md-5">
                <input 
                  type="text" 
                  className="form-control bg-white border-secondary text-dark" 
                  placeholder="Search by title, type..."
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                />
              </div>
              <div className="col-6 col-md-3">
                <select 
                  className="form-select bg-white border-secondary text-dark"
                  value={severityFilter}
                  onChange={(e) => setSeverityFilter(e.target.value)}
                >
                  <option value="ALL">All Severities</option>
                  <option value="LOW">Low</option>
                  <option value="MEDIUM">Medium</option>
                  <option value="HIGH">High</option>
                  <option value="CRITICAL">Critical</option>
                </select>
              </div>
              <div className="col-6 col-md-4">
                <select 
                  className="form-select bg-white border-secondary text-dark"
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                >
                  <option value="ALL">All Statuses</option>
                  <option value="NEW">New</option>
                  <option value="PROCESSING">Processing</option>
                  <option value="REVIEW_PENDING">Review Pending</option>
                  <option value="VERIFIED">Verified</option>
                  <option value="REJECTED">Rejected</option>
                  <option value="ARCHIVED">Archived</option>
                </select>
              </div>
            </div>

            {loading ? (
              <div className="text-center py-5 text-secondary">
                <span className="spinner-border spinner-border-sm me-2"></span>
                Loading similarities...
              </div>
            ) : filteredPairs.length > 0 ? (
              <div className="table-responsive">
                <table className="table table-striped table-hover align-middle mb-0 text-dark">
                  <thead className="table-light text-secondary font-monospace" style={{ fontSize: '0.75rem' }}>
                    <tr>
                      <th>Type</th>
                      <th>Files / Documents</th>
                      <th>Similarity %</th>
                      <th>Conflict Items</th>
                      <th>Confidence</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredPairs.map((pair) => {
                      const types = pair.conflictTypes;
                      let typeLabel = 'SIMILARITY';
                      let typeClass = 'badge bg-primary text-white';
                      if (types.has('CONFLICTING')) {
                        typeLabel = 'CONFLICTING';
                        typeClass = 'badge bg-danger text-white';
                      } else if (types.has('DUPLICATE')) {
                        typeLabel = 'DUPLICATE';
                        typeClass = 'badge bg-warning text-dark';
                      } else if (types.has('OUTDATED')) {
                        typeLabel = 'OUTDATED';
                        typeClass = 'badge bg-warning text-dark';
                      } else if (types.has('CONSISTENT')) {
                        typeLabel = 'CONSISTENT';
                        typeClass = 'badge bg-success text-white';
                      }

                      const itemNoun = typeLabel === 'CONSISTENT' ? 'Matched Item' : typeLabel === 'DUPLICATE' ? 'Duplicate Item' : 'Compared Item';

                      return (
                        <tr 
                          key={pair.pairKey} 
                          onClick={() => selectPair(pair, 0)}
                          style={{ cursor: 'pointer' }}
                          className={selectedPair?.pairKey === pair.pairKey ? 'table-active' : ''}
                        >
                          <td className="font-monospace small">
                            <span className={`${typeClass} px-2 py-1 font-monospace`} style={{ fontSize: '0.65rem' }}>{typeLabel}</span>
                          </td>
                          <td className="small text-truncate" style={{ maxWidth: '180px' }}>
                            <div className="fw-semibold text-dark">{pair.source_title}</div>
                            <div className="text-muted" style={{ fontSize: '0.75rem' }}>vs {pair.target_title}</div>
                          </td>
                          <td className="font-monospace fw-bold text-dark">{(pair.maxSimilarity * 100).toFixed(0)}%</td>
                          <td className="font-monospace text-primary fw-bold small">
                            {pair.conflicts.length} {itemNoun}{pair.conflicts.length > 1 ? 's' : ''}
                          </td>
                          <td className="font-monospace text-dark">{(pair.maxConfidence * 100).toFixed(0)}%</td>
                          <td>
                            <span className="badge bg-light border border-secondary text-secondary" style={{ fontSize: '0.65rem' }}>
                              {pair.pendingCount > 0 ? 'Needs Review' : 'Verified'}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="text-center py-5 text-muted small">
                No similarities matched active filter parameters.
              </div>
            )}
          </div>
        </div>

        {/* Human review workflow control Panel Column */}
        <div className="col-12 col-lg-5">
          <div className="card border-0 shadow-sm p-4 bg-white text-dark h-100 d-flex flex-column justify-content-between" style={{ maxHeight: 'calc(100vh - 120px)', overflowY: 'auto' }}>
            {selectedConflict ? (
              <div>
                <div className="d-flex justify-content-between align-items-start pb-3 border-bottom border-secondary mb-3">
                  <div>
                    <h5 className="fw-bold text-dark mb-1">
                      {selectedPair ? `${selectedPair.source_title} vs ${selectedPair.target_title}` : 'Similarity Details'}
                    </h5>
                    <span className="text-muted font-monospace small" style={{ fontSize: '0.7rem' }}>
                      ID: {selectedConflict.conflict_id.substring(0, 8)} | Strategy: {selectedConflict.strategy_used || 'Universal'}
                    </span>
                  </div>
                  <span className="badge bg-success px-3 py-1 font-monospace" style={{ fontSize: '0.7rem' }}>
                    CONFIDENCE: {(selectedConflict.confidence_score * 100).toFixed(0)}%
                  </span>
                </div>

                {/* Dynamic Breakdown Selector Tabs for multi-item file pairs */}
                {selectedPair && selectedPair.conflicts.length > 1 && (() => {
                  const types = selectedPair.conflictTypes || new Set();
                  let breakdownTitle = 'Compared Items Breakdown';
                  let itemPrefix = 'Item';
                  if (types.has('CONFLICTING')) {
                    breakdownTitle = 'Conflict Items Breakdown';
                    itemPrefix = 'Conflict';
                  } else if (types.has('DUPLICATE')) {
                    breakdownTitle = 'Duplicate Items Breakdown';
                    itemPrefix = 'Duplicate';
                  } else if (types.has('CONSISTENT')) {
                    breakdownTitle = 'Matched Items Breakdown';
                    itemPrefix = 'Match';
                  }

                  return (
                    <div className="mb-3 bg-light p-2 rounded border border-secondary">
                      <div className="d-flex justify-content-between align-items-center mb-1">
                        <span className="text-primary font-monospace small fw-bold">
                          {breakdownTitle} ({selectedPair.conflicts.length} Total)
                        </span>
                      </div>
                      <div className="d-flex flex-wrap gap-1 overflow-auto" style={{ maxHeight: '80px' }}>
                        {selectedPair.conflicts.map((item, idx) => {
                          const itemType = item.conflict_type;
                          const currentPrefix = itemType === 'CONSISTENT' ? 'Match' : itemType === 'DUPLICATE' ? 'Duplicate' : itemType === 'CONFLICTING' ? 'Conflict' : itemPrefix;
                          return (
                            <button
                              key={item.id || idx}
                              className={`btn btn-sm font-monospace py-1 px-2 ${selectedConflictIndex === idx ? 'btn-primary text-white fw-bold' : 'btn-outline-secondary text-dark'}`}
                              onClick={() => selectPair(selectedPair, idx)}
                              style={{ fontSize: '0.7rem' }}
                            >
                              {currentPrefix} #{idx + 1}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  );
                })()}

                {/* Review Timeline Milestone progress */}
                <div className="mb-4 bg-light rounded p-3 border border-secondary">
                  <h6 className="text-secondary small font-monospace mb-3">Review Progress Status</h6>
                  <div className="d-flex justify-content-between align-items-center position-relative">
                    {/* Progress line */}
                    <div className="position-absolute w-100 bg-secondary" style={{ height: '2px', top: '10px', left: 0, zIndex: 1 }}></div>
                    <div className="position-absolute bg-success" style={{ 
                      height: '2px', 
                      top: '10px', 
                      left: 0, 
                      zIndex: 2, 
                      width: selectedConflict.status === 'VERIFIED' ? '100%' : 
                             selectedConflict.status === 'REVIEW_PENDING' ? '75%' : 
                             selectedConflict.status === 'PROCESSING' ? '50%' : '25%'
                    }}></div>

                    {['NEW', 'PROCESSING', 'REVIEW_PENDING', 'VERIFIED'].map((step, idx) => (
                      <div key={step} className="d-flex flex-column align-items-center position-relative" style={{ zIndex: 10 }}>
                        <div className={`rounded-circle d-flex align-items-center justify-content-center ${
                          selectedConflict.status === step ? 'bg-success text-white fw-bold' : 'bg-light text-secondary border border-secondary'
                        }`} style={{ width: '22px', height: '22px', fontSize: '0.7rem' }}>
                          {idx + 1}
                        </div>
                        <span className="text-secondary font-monospace mt-1" style={{ fontSize: '0.6rem' }}>
                          {step === 'REVIEW_PENDING' ? 'Needs Review' : step}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Evidence Breakdown Card (WHERE + WHAT + WHY) */}
                {renderEvidenceBreakdown(selectedConflict)}

                {/* Data Integrity check */}
                {(() => {
                  const srcEmpId = selectedConflict.source_record?.employee_id;
                  const tgtEmpId = selectedConflict.target_record?.employee_id;
                  if (srcEmpId && tgtEmpId && srcEmpId !== tgtEmpId) {
                    console.error(`Data Inconsistency Detected: Mismatched Employee IDs! Source: ${srcEmpId} vs Target: ${tgtEmpId}`);
                    return (
                      <div className="alert alert-danger font-monospace border-0 bg-danger bg-opacity-10 text-danger mb-3 p-3 small">
                        <strong className="d-block mb-1">⚠️ DATA INCONSISTENCY DETECTED</strong>
                        Mismatched Employee IDs paired! [Source: {srcEmpId} vs Target: {tgtEmpId}]. Please contact your system administrator.
                      </div>
                    );
                  }
                  return null;
                })()}

                {/* Employee Summary Card */}
                {selectedConflict.source_record && (
                  <div className="card bg-success bg-opacity-10 border-success border-0 mb-3 p-3 text-dark">
                    <span className="text-success fw-bold font-monospace small text-uppercase">Employee Details</span>
                    <h5 className="fw-bold text-dark mb-0 mt-1">{selectedConflict.source_record.name || 'N/A'}</h5>
                    <span className="text-secondary small font-monospace mt-1 d-block">
                      <strong>ID:</strong> {selectedConflict.source_record.employee_id || 'N/A'} | 
                      <strong> Role:</strong> {selectedConflict.source_record.role || 'N/A'} | 
                      <strong> Department:</strong> {selectedConflict.source_record.department || 'N/A'}
                    </span>
                  </div>
                )}

                {/* Source and Target Records Stacked Display */}
                {selectedConflict.source_record && selectedConflict.target_record && (
                  <div className="row g-2 mb-3">
                    <div className="col-12 col-md-6">
                      <div className="card bg-light border-secondary h-100">
                        <div className="card-header bg-secondary text-white py-1 px-3 fw-bold small font-monospace">Uploaded Record</div>
                        <div className="card-body p-2" style={{ maxHeight: '200px', overflowY: 'auto' }}>
                          <table className="table table-sm table-borderless mb-0 small font-monospace text-dark" style={{ fontSize: '0.75rem' }}>
                            <tbody>
                              {Object.entries(selectedConflict.source_record).map(([k, v]) => (
                                v !== null && v !== undefined && k !== 'notes' && (
                                  <tr key={k}>
                                    <td className="text-secondary fw-semibold py-0" style={{ width: '45%' }}>{k.replace('_', ' ').toUpperCase()}</td>
                                    <td className="text-dark fw-bold py-0">{String(v)}</td>
                                  </tr>
                                )
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    </div>
                    <div className="col-12 col-md-6">
                      <div className="card bg-light border-secondary h-100">
                        <div className="card-header bg-secondary text-white py-1 px-3 fw-bold small font-monospace">Current Record</div>
                        <div className="card-body p-2" style={{ maxHeight: '200px', overflowY: 'auto' }}>
                          <table className="table table-sm table-borderless mb-0 small font-monospace text-dark" style={{ fontSize: '0.75rem' }}>
                            <tbody>
                              {Object.entries(selectedConflict.target_record).map(([k, v]) => (
                                v !== null && v !== undefined && k !== 'notes' && (
                                  <tr key={k}>
                                    <td className="text-secondary fw-semibold py-0" style={{ width: '45%' }}>{k.replace('_', ' ').toUpperCase()}</td>
                                    <td className="text-dark fw-bold py-0">{String(v)}</td>
                                  </tr>
                                )
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    </div>
                  </div>
                )}

                {/* Changed Fields Table */}
                <h6 className="text-secondary fw-bold mb-2 small font-monospace text-uppercase">Changed Fields</h6>
                {(() => {
                  const src = selectedConflict.source_record || {};
                  const tgt = selectedConflict.target_record || {};
                  const diffs = [];
                  
                  const keys = Array.from(new Set([...Object.keys(src), ...Object.keys(tgt)]));
                  keys.forEach(k => {
                    if (k === 'notes' || k === 'id' || k === 'knowledge_document' || k === 'created_at' || k === 'updated_at') return;
                    const srcVal = src[k] !== null && src[k] !== undefined ? String(src[k]).trim() : '';
                    const tgtVal = tgt[k] !== null && tgt[k] !== undefined ? String(tgt[k]).trim() : '';
                    
                    // Only include as diff if both sides have values that differ, or if key ID is mismatched
                    const bothHaveValues = srcVal !== '' && tgtVal !== '';
                    const isKeyIdMismatch = k === 'employee_id' && (srcVal !== '' || tgtVal !== '');
                    
                    if ((bothHaveValues || isKeyIdMismatch) && srcVal.toLowerCase() !== tgtVal.toLowerCase()) {
                      diffs.push({
                        field: k.replace(/_/g, ' ').toUpperCase(),
                        src: srcVal || 'N/A',
                        tgt: tgtVal || 'N/A'
                      });
                    }
                  });

                  if (diffs.length === 0 && selectedConflict.evidence?.conflicting_facts?.length > 0) {
                    selectedConflict.evidence.conflicting_facts.forEach(cf => {
                      diffs.push({
                        field: (cf.fact_name || 'DOCUMENT CONTENT').toUpperCase(),
                        src: cf.source_a_value || 'N/A',
                        tgt: cf.source_b_value || 'N/A'
                      });
                    });
                  }

                  if (diffs.length === 0 && selectedConflict.conflict_type === 'CONFLICTING' && selectedConflict.source_text && selectedConflict.target_text) {
                    if (selectedConflict.source_text.trim().toLowerCase() !== selectedConflict.target_text.trim().toLowerCase()) {
                      diffs.push({
                        field: 'DOCUMENT CONTENT',
                        src: selectedConflict.source_text.trim(),
                        tgt: selectedConflict.target_text.trim()
                      });
                    }
                  }

                  if (diffs.length > 0) {
                    return (
                      <div className="table-responsive rounded border border-secondary mb-3 bg-white" style={{ maxWidth: '100%', overflowX: 'auto' }}>
                        <table className="table table-striped table-hover align-middle mb-0 text-dark small" style={{ tableLayout: 'fixed', width: '100%' }}>
                          <thead className="table-light font-monospace" style={{ fontSize: '0.75rem' }}>
                            <tr>
                              <th style={{ width: '28%' }}>Field</th>
                              <th className="text-danger" style={{ width: '36%' }}>Uploaded Record</th>
                              <th className="text-success" style={{ width: '36%' }}>Current Record</th>
                            </tr>
                          </thead>
                          <tbody>
                            {diffs.map((d, idx) => {
                              let srcDisplay = d.src !== null && d.src !== undefined ? String(d.src) : '';
                              let tgtDisplay = d.tgt !== null && d.tgt !== undefined ? String(d.tgt) : '';
                              if (d.field === 'DOCUMENT CONTENT') {
                                if (srcDisplay.length > 120) srcDisplay = srcDisplay.substring(0, 120) + '...';
                                if (tgtDisplay.length > 120) tgtDisplay = tgtDisplay.substring(0, 120) + '...';
                              }
                              return (
                                <tr key={idx}>
                                  <td className="fw-bold text-dark font-monospace" style={{ wordBreak: 'break-word', fontSize: '0.75rem' }}>{d.field}</td>
                                  <td className="text-danger font-monospace fw-bold" style={{ wordBreak: 'break-word', whiteSpace: 'pre-wrap', fontSize: '0.75rem' }}>
                                    {srcDisplay || <span className="text-muted small">None</span>}
                                  </td>
                                  <td className="text-success font-monospace fw-bold" style={{ wordBreak: 'break-word', whiteSpace: 'pre-wrap', fontSize: '0.75rem' }}>
                                    {tgtDisplay || <span className="text-muted small">None</span>}
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                    );
                  } else {
                    return (
                      <div className="alert alert-info py-2 px-3 small border-0 bg-light text-dark font-monospace mb-3">
                        {selectedConflict.explanation || "No property differences identified between these compared entries."}
                      </div>
                    );
                  }
                })()}

                {/* Extracted Document Content Preview Box */}
                {selectedConflict.source_text && selectedConflict.target_text && (
                  <div className="card bg-white border border-secondary mb-3 shadow-sm">
                    <div className="card-header bg-light text-dark py-1 px-3 d-flex justify-content-between align-items-center">
                      <span className="fw-bold small font-monospace">📖 Extracted Content Comparison</span>
                      <span className="badge bg-success font-monospace" style={{ fontSize: '0.65rem' }}>
                        OCR & Content Engine Extracted
                      </span>
                    </div>
                    <div className="card-body p-2">
                      <div className="row g-2">
                        <div className="col-12 col-md-6">
                          <div className="text-secondary fw-semibold font-monospace mb-1" style={{ fontSize: '0.65rem' }}>
                            Uploaded File ({selectedPair?.source_title || 'Uploaded'}):
                          </div>
                          <div className="bg-light p-2 rounded text-dark font-monospace text-break border border-secondary" style={{ maxHeight: '160px', overflowY: 'auto', fontSize: '0.7rem', whiteSpace: 'pre-wrap' }}>
                            {selectedConflict.source_text}
                          </div>
                        </div>
                        <div className="col-12 col-md-6">
                          <div className="text-secondary fw-semibold font-monospace mb-1" style={{ fontSize: '0.65rem' }}>
                            Current File ({selectedPair?.target_title || 'Current'}):
                          </div>
                          <div className="bg-light p-2 rounded text-dark font-monospace text-break border border-secondary" style={{ maxHeight: '160px', overflowY: 'auto', fontSize: '0.7rem', whiteSpace: 'pre-wrap' }}>
                            {selectedConflict.target_text}
                          </div>
                        </div>
                      </div>
                    </div>
                  </div>
                )}

                {/* Detailed Text Line Differences Visualizer */}
                {renderTextDiffVisualizer(selectedConflict.source_text, selectedConflict.target_text)}

                {/* Extra metrics hidden in collapsed Technical Details Accordion */}
                <div className="accordion accordion-flush bg-white border border-secondary rounded mb-4" id="detailsAccordion">
                  <div className="accordion-item bg-white border-secondary">
                    <h2 className="accordion-header">
                      <button className="accordion-button bg-light text-success fw-bold small font-monospace py-2 collapsed" type="button" data-bs-toggle="collapse" data-bs-target="#collapseOne">
                        Technical Details
                      </button>
                    </h2>
                    <div id="collapseOne" className="accordion-collapse collapse" data-bs-parent="#detailsAccordion">
                      <div className="accordion-body font-monospace p-3 text-dark bg-white">
                        <div className="small mb-2"><strong>Model Used:</strong> SBERT MiniLM</div>
                        <div className="small mb-2"><strong>Match Similarity:</strong> {(selectedConflict.overall_similarity * 100).toFixed(2)}%</div>
                        <div className="small mb-2"><strong>Severity Level:</strong> {selectedConflict.severity}</div>
                        <div className="small mb-3"><strong>Conflict Classification:</strong> {selectedConflict.conflict_type}</div>
                        <hr className="my-2 border-secondary" />
                        <span className="text-secondary small d-block mb-1">Raw Trace JSON:</span>
                        <pre className="text-dark mb-0 small overflow-auto p-2 bg-light rounded" style={{ maxHeight: '150px', fontSize: '0.7rem' }}>
                          {JSON.stringify(selectedConflict.processing_trace, null, 2)}
                        </pre>
                      </div>
                    </div>
                  </div>
                </div>

                {/* Workflow Controls Panel Form */}
                {activeReview ? (
                  <div className="border-top border-secondary pt-3">
                    <h6 className="text-dark fw-bold mb-3 font-monospace">Review Verdict</h6>
                    
                    <div className="mb-3">
                      <label className="form-label text-secondary small font-monospace">Decision Classification</label>
                      <select 
                        className="form-select bg-white border-secondary text-success font-monospace"
                        value={decision}
                        onChange={(e) => setDecision(e.target.value)}
                      >
                        <option value="CONFIRMED">Confirmed Conflict</option>
                        <option value="FALSE_POSITIVE">False Positive</option>
                        <option value="NEEDS_MORE_REVIEW">Needs More Review</option>
                      </select>
                    </div>

                    <div className="mb-3">
                      <label className="form-label text-secondary small font-monospace">Comments & Explanations</label>
                      <textarea 
                        className="form-control bg-white border-secondary text-dark small" 
                        rows="2"
                        placeholder="Explain rationale for validation decision..."
                        value={comments}
                        onChange={(e) => setComments(e.target.value)}
                      />
                    </div>

                    {/* Action buttons */}
                    <div className="d-flex gap-2 mb-3">
                      <button 
                        className="btn btn-sm btn-success flex-grow-1 fw-bold" 
                        onClick={() => handleSubmitReview('APPROVED')}
                        disabled={actionProcessing}
                      >Approve Review</button>
                      <button 
                        className="btn btn-sm btn-danger flex-grow-1 fw-bold" 
                        onClick={() => handleSubmitReview('REJECTED')}
                        disabled={actionProcessing}
                      >Reject Candidate</button>
                    </div>

                    {/* Resolution Section (Accessible directly for selected conflict) */}
                    {selectedConflict && (
                      <div className="border-top border-secondary pt-3 mt-3">
                        <h6 className="text-dark fw-bold mb-3 font-monospace">Choose Resolution Option</h6>
                        
                        <div className="row g-2 mb-3">
                          <div className="col-6">
                            <button className="btn btn-sm btn-outline-success w-100 fw-bold" onClick={() => handleResolve('KEEP_SOURCE')}>Keep Uploaded</button>
                          </div>
                          <div className="col-6">
                            <button className="btn btn-sm btn-outline-success w-100 fw-bold" onClick={() => handleResolve('KEEP_TARGET')}>Keep Existing</button>
                          </div>
                          <div className="col-6">
                            <button className="btn btn-sm btn-outline-warning w-100 fw-bold text-dark" onClick={() => handleResolve('MERGE')}>Merge Data</button>
                          </div>
                          <div className="col-6">
                            <button className="btn btn-sm btn-outline-danger w-100 fw-bold" onClick={() => handleResolve('IGNORE')}>Ignore / Dismiss</button>
                          </div>
                        </div>

                        <div className="mb-3">
                          <label className="form-label text-secondary small font-monospace">Manual Edit Record Fields (JSON)</label>
                          <textarea 
                            className="form-control bg-white border-secondary text-success font-monospace small" 
                            rows="4"
                            value={customEditData}
                            onChange={(e) => setCustomEditData(e.target.value)}
                          />
                          <button 
                            className="btn btn-sm btn-success w-100 mt-2 py-2 fw-bold font-monospace" 
                            onClick={() => handleResolve('MANUAL_EDIT')}
                          >
                            Execute Manual Resolve
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="text-center py-4 text-secondary small">
                    Initializing workflow action panel...
                  </div>
                )}
              </div>
            ) : (
              <div className="d-flex flex-column justify-content-center align-items-center flex-grow-1 text-center text-muted py-5">
                <svg width="68" height="68" fill="none" viewBox="0 0 24 24" stroke="currentColor" className="mb-3 text-success opacity-50">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth="1.5" d="M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z" />
                </svg>
                <p className="fw-bold text-dark fs-5 mb-1">Awaiting Conflict Selection</p>
                <p className="small text-secondary px-4">Select a conflict pair from the table on the left to verify details, compare values, and select resolution actions.</p>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export default ConflictConsole;
