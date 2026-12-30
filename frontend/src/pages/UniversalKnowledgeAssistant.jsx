import React, { useState, useEffect, useRef } from 'react';
import client from '../api/client';

const renderText = (val) => {
  if (val === null || val === undefined) return '';
  if (typeof val === 'object') {
    if (val.text) return String(val.text);
    return JSON.stringify(val);
  }
  return String(val);
};

const renderInlineMarkdown = (line, keyPrefix = '') => {
  const parts = String(line || '').split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, i) => {
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
      return <strong key={`${keyPrefix}-${i}`}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) {
      return (
        <code key={`${keyPrefix}-${i}`} style={{ backgroundColor: 'rgba(15, 23, 42, 0.08)', padding: '1px 5px', borderRadius: '4px', fontSize: '0.92em' }}>
          {part.slice(1, -1)}
        </code>
      );
    }
    return <React.Fragment key={`${keyPrefix}-${i}`}>{part}</React.Fragment>;
  });
};

const renderFormattedText = (val) => {
  const text = renderText(val);
  const lines = text.split('\n');
  const blocks = [];
  let idx = 0;

  while (idx < lines.length) {
    const line = lines[idx];
    const trimmed = line.trim();

    if (/^[-*•]\s+/.test(trimmed)) {
      const items = [];
      while (idx < lines.length && /^[-*•]\s+/.test(lines[idx].trim())) {
        items.push(lines[idx].trim().replace(/^[-*•]\s+/, ''));
        idx += 1;
      }
      blocks.push(
        <ul key={`ul-${idx}`} style={{ margin: '6px 0', paddingLeft: '18px' }}>
          {items.map((it, j) => (
            <li key={j} style={{ marginBottom: '3px' }}>{renderInlineMarkdown(it, `li-${idx}-${j}`)}</li>
          ))}
        </ul>
      );
      continue;
    }

    if (trimmed.includes('|') && idx + 1 < lines.length && /^\s*\|?[\s:\-|]+\|\s*$/.test(lines[idx + 1])) {
      const parseRow = (r) => r.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim());
      const headers = parseRow(trimmed);
      idx += 2;
      const rows = [];
      while (idx < lines.length && lines[idx].trim().includes('|')) {
        rows.push(parseRow(lines[idx]));
        idx += 1;
      }
      blocks.push(
        <div key={`tbl-${idx}`} style={{ overflowX: 'auto', margin: '8px 0' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '12px' }}>
            <thead>
              <tr>
                {headers.map((h, hi) => (
                  <th key={hi} style={{ textAlign: 'left', padding: '6px 8px', borderBottom: '2px solid #cbd5e1', backgroundColor: 'rgba(15, 23, 42, 0.04)' }}>
                    {renderInlineMarkdown(h, `th-${idx}-${hi}`)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, ri) => (
                <tr key={ri}>
                  {row.map((cell, ci) => (
                    <td key={ci} style={{ padding: '5px 8px', borderBottom: '1px solid #e2e8f0' }}>
                      {renderInlineMarkdown(cell, `td-${idx}-${ri}-${ci}`)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }

    if (trimmed === '') {
      blocks.push(<div key={`sp-${idx}`} style={{ height: '6px' }} />);
    } else {
      blocks.push(<div key={`ln-${idx}`}>{renderInlineMarkdown(line, `ln-${idx}`)}</div>);
    }
    idx += 1;
  }

  return blocks;
};

const getFileTypeLabel = (filename) => {
  const parts = String(filename || '').split('.');
  if (parts.length < 2) return 'FILE';
  return parts.pop().toUpperCase().slice(0, 8);
};

export default function UniversalKnowledgeAssistant() {
  const [query, setQuery] = useState('');
  const [activeSessionId, setActiveSessionId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [activeMessage, setActiveMessage] = useState(null);
  const [activeTab, setActiveTab] = useState('answer');
  const [loading, setLoading] = useState(false);
  const [reindexing, setReindexing] = useState(false);
  const [sessions, setSessions] = useState([]);
  const [answerDepth, setAnswerDepth] = useState('direct');
  const [deleteModalSession, setDeleteModalSession] = useState(null);

  // Per-conversation File Context state (Repository-backed selector)
  const [activeFileContext, setActiveFileContext] = useState(null);
  const [fileContextError, setFileContextError] = useState('');
  const [fileContextLoading, setFileContextLoading] = useState(false);
  const [repoType, setRepoType] = useState('personal');
  const [repoDocs, setRepoDocs] = useState([]);
  const [loadingRepoDocs, setLoadingRepoDocs] = useState(false);
  const [repoDocsError, setRepoDocsError] = useState('');
  const [docSearchQuery, setDocSearchQuery] = useState('');
  const [showFileSelector, setShowFileSelector] = useState(true);

  const messagesEndRef = useRef(null);
  const activeSessionRef = useRef(null);
  const requestSeqRef = useRef(0);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  };

  const fetchRepoDocuments = async (sourceType) => {
    setLoadingRepoDocs(true);
    setRepoDocsError('');
    try {
      const res = await client.get('repository/documents/', {
        params: { repository_type: sourceType },
      });
      const rawDocs = res.data;
      const docs = Array.isArray(rawDocs)
        ? rawDocs
        : Array.isArray(rawDocs?.data)
        ? rawDocs.data
        : Array.isArray(rawDocs?.results)
        ? rawDocs.results
        : [];
      const scopedDocs = docs.filter((doc) => {
        const isPersonalDoc =
          doc.repository_type === 'personal' ||
          doc.metadata?.repository_type === 'personal' ||
          doc.folder?.repository_type === 'personal' ||
          (doc.logical_path && doc.logical_path.toLowerCase().startsWith('personal/'));
        return sourceType === 'personal' ? isPersonalDoc : !isPersonalDoc;
      });
      setRepoDocs(scopedDocs);
    } catch (err) {
      console.error(`Failed to load ${sourceType} repository documents:`, err);
      setRepoDocs([]);
      setRepoDocsError(`Failed to load ${sourceType === 'personal' ? 'Personal' : 'Team'} Repository documents.`);
    } finally {
      setLoadingRepoDocs(false);
    }
  };

  useEffect(() => {
    fetchSessions();
    fetchRepoDocuments('personal');
  }, []);

  useEffect(() => {
    scrollToBottom();
  }, [messages, loading]);

  const fetchSessions = async () => {
    try {
      const resp = await client.get('knowledge-assistant/sessions/');
      if (resp.data) {
        setSessions(resp.data);
        if (resp.data.length > 0 && !activeSessionId) {
          loadSession(resp.data[0].id);
        }
      }
    } catch (err) {
      console.error('Failed to fetch assistant sessions:', err);
    }
  };

  const loadSession = async (sessionId) => {
    const reqSeq = ++requestSeqRef.current;
    activeSessionRef.current = sessionId;
    setActiveSessionId(sessionId);
    setActiveMessage(null);
    setActiveTab('answer');
    setAnswerDepth('direct');
    setFileContextError('');
    try {
      const resp = await client.get(`knowledge-assistant/sessions/${sessionId}/`);
      if (requestSeqRef.current !== reqSeq || activeSessionRef.current !== sessionId) return;
      const sData = resp.data;
      const loadedCtx = sData.active_file_context || null;
      setMessages(sData.messages || []);
      setActiveFileContext(loadedCtx);
      if (loadedCtx?.repository_type && (loadedCtx.repository_type === 'personal' || loadedCtx.repository_type === 'team')) {
        setRepoType(loadedCtx.repository_type);
        fetchRepoDocuments(loadedCtx.repository_type);
      }
      if (sData.messages && sData.messages.length > 0) {
        const lastAssistant = [...sData.messages].reverse().find(m => m.role === 'assistant');
        setActiveMessage(lastAssistant || null);
      } else {
        setActiveMessage(null);
      }
    } catch (err) {
      console.error(`Failed to load session ${sessionId}:`, err);
    }
  };

  const handleNewChat = () => {
    requestSeqRef.current += 1;
    activeSessionRef.current = null;
    setActiveSessionId(null);
    setMessages([]);
    setActiveMessage(null);
    setActiveTab('answer');
    setAnswerDepth('direct');
    setActiveFileContext(null);
    setFileContextError('');
    setQuery('');
  };

  const handleRepoTypeChange = async (newRepoType) => {
    if (newRepoType === repoType) return;
    setRepoType(newRepoType);
    setDocSearchQuery('');
    setFileContextError('');
    // Do not silently retain files from a different repository when switching
    if (activeFileContext && activeFileContext.repository_type && activeFileContext.repository_type !== newRepoType) {
      await handleClearFileContext();
    }
    fetchRepoDocuments(newRepoType);
  };

  const handleSelectRepoDocument = async (docId) => {
    if (!docId || fileContextLoading) return;
    // Prevent duplicate selection of the already-active document
    if (activeFileContext && String(activeFileContext.document_id) === String(docId)) {
      return;
    }
    const chosenDoc = repoDocs.find((d) => String(d.id) === String(docId));
    if (!chosenDoc) return;

    setFileContextLoading(true);
    setFileContextError('');
    try {
      let targetSessionId = activeSessionId;
      if (!targetSessionId) {
        const sResp = await client.post('knowledge-assistant/sessions/', { title: 'New Conversation' });
        targetSessionId = sResp.data.id;
        activeSessionRef.current = targetSessionId;
        setActiveSessionId(targetSessionId);
      }
      const resp = await client.post(`knowledge-assistant/sessions/${targetSessionId}/file-context/`, {
        document_id: chosenDoc.id,
        file_path: chosenDoc.logical_path || chosenDoc.title,
      });
      setActiveFileContext(resp.data.active_file_context || null);
      fetchSessions();
    } catch (err) {
      const msg = err.response?.data?.message || err.response?.data?.error || 'Could not select repository document.';
      setFileContextError(msg);
    } finally {
      setFileContextLoading(false);
    }
  };

  const handleClearFileContext = async () => {
    if (!activeSessionId || fileContextLoading) {
      setActiveFileContext(null);
      setFileContextError('');
      return;
    }
    setFileContextLoading(true);
    setFileContextError('');
    try {
      await client.post(`knowledge-assistant/sessions/${activeSessionId}/file-context/`, {
        action: 'clear'
      });
      setActiveFileContext(null);
      fetchSessions();
    } catch (err) {
      setFileContextError('Failed to remove file context.');
    } finally {
      setFileContextLoading(false);
    }
  };

  const handleDeleteSessionConfirm = async () => {
    if (!deleteModalSession) return;
    const targetId = deleteModalSession.id;
    try {
      await client.delete(`knowledge-assistant/sessions/${targetId}/`);
      setDeleteModalSession(null);
      
      const updatedList = sessions.filter(s => s.id !== targetId);
      setSessions(updatedList);
      
      if (activeSessionId === targetId) {
        if (updatedList.length > 0) {
          loadSession(updatedList[0].id);
        } else {
          handleNewChat();
        }
      }
    } catch (err) {
      console.error(`Failed to delete session ${targetId}:`, err);
      alert('Failed to delete conversation.');
    }
  };

  const handleSendQuery = async (e) => {
    e.preventDefault();
    if (!query.trim() || loading) return;

    const userText = query;
    const reqSeq = ++requestSeqRef.current;
    const sentFromSessionId = activeSessionId;
    setQuery('');
    setLoading(true);
    setFileContextError('');

    const tempUserMsg = { id: `user-${reqSeq}`, role: 'user', content: userText, created_at: new Date().toISOString() };
    setMessages(prev => [...prev, tempUserMsg]);

    try {
      const resp = await client.post('knowledge-assistant/chat/', {
        query: userText,
        session_id: sentFromSessionId,
        document_id: activeFileContext?.document_id || null,
      });

      const data = resp.data;
      // Ignore stale response if user switched to a different conversation while waiting
      if (requestSeqRef.current !== reqSeq) return;
      activeSessionRef.current = data.session_id;
      setActiveSessionId(data.session_id);
      if (data.active_file_context !== undefined) {
        setActiveFileContext(data.active_file_context);
      }

      const assistantMsg = {
        id: data.message_id || `asst-${reqSeq}`,
        role: 'assistant',
        query_text: userText,
        content: data.answer,
        response_levels: data.response_levels || {},
        evidence_and_sources: data.evidence_and_sources || {},
        kg_path: data.kg_path || data.knowledge_paths || [],
        claims_mapping: data.claims_mapping || [],
        observed_patterns: data.observed_patterns || [],
        intent_category: data.intent_category,
        retrieval_method: data.retrieval_method,
        evidence_chunks: data.evidence_chunks || [],
        knowledge_paths: data.knowledge_paths || [],
        sources: data.sources || [],
        model_used: data.model_used,
        latency_seconds: data.latency_seconds,
        created_at: data.created_at
      };

      setMessages(prev => [...prev, assistantMsg]);
      setActiveMessage(assistantMsg);
      setActiveTab('answer');
      setAnswerDepth('direct');

      // Refresh session sidebar list to reflect new title/count
      fetchSessions();
    } catch (err) {
      if (requestSeqRef.current !== reqSeq) return;
      console.error('Chat execution failed:', err);
      const detailMsg = err.response?.data?.message || err.response?.data?.error || err.response?.data?.detail || err.message;
      const errorMsg = {
        id: `err-${reqSeq}`,
        role: 'assistant',
        query_text: userText,
        content: detailMsg ? `Failed to process query: ${detailMsg}` : 'Failed to process query. Ensure local Ollama daemon and Django backend are running.',
        evidence_chunks: [],
        knowledge_paths: [],
        sources: []
      };
      setMessages(prev => [...prev, errorMsg]);
      setActiveMessage(errorMsg);
    } finally {
      if (requestSeqRef.current === reqSeq) {
        setLoading(false);
      }
    }
  };

  const handleReindex = async () => {
    setReindexing(true);
    try {
      const resp = await client.post('knowledge-assistant/reindex/', {});
      alert(`Re-index complete!\nVector chunks: ${resp.data.vector_chunks}\nGraph nodes: ${resp.data.graph_nodes}`);
    } catch (err) {
      console.error('Re-index failed:', err);
      alert('Failed to re-index dataset library.');
    } finally {
      setReindexing(false);
    }
  };

  // Active Session Title
  const activeSessionObj = sessions.find(s => s.id === activeSessionId);
  const activeSessionTitle = activeSessionObj ? activeSessionObj.title : 'New Conversation';

  return (
    <div className="ka-shell">
      
      {/* LEFT SIDEBAR: ChatGPT-Style Conversations */}
      <div className="ka-sidebar">
        
        {/* Sidebar Header + New Chat Button */}
        <div style={{ padding: '16px', borderBottom: '1px solid #1e293b', flexShrink: 0 }}>
          <div style={{ fontSize: '14px', fontWeight: '700', color: '#93c5fd', marginBottom: '12px', display: 'flex', alignItems: 'center', gap: '8px' }}>
            <span>🧠</span> Enterprise Assistant
          </div>
          <button
            onClick={handleNewChat}
            style={{
              width: '100%',
              backgroundColor: '#2563eb',
              color: '#fff',
              border: 'none',
              padding: '10px 14px',
              borderRadius: '8px',
              fontWeight: '600',
              fontSize: '14px',
              cursor: 'pointer',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              gap: '8px',
              boxShadow: '0 2px 4px rgba(0,0,0,0.2)'
            }}
          >
            <span>+</span> New Chat
          </button>
        </div>

        {/* Conversation History List */}
        <div style={{ flex: 1, minHeight: 0, overflowY: 'auto', padding: '12px 8px' }}>
          <div style={{ fontSize: '11px', fontWeight: '700', color: '#64748b', textTransform: 'uppercase', padding: '0 8px 8px 8px' }}>
            Recent Conversations
          </div>

          {sessions.length === 0 ? (
            <div style={{ fontSize: '13px', color: '#64748b', padding: '12px 8px', fontStyle: 'italic' }}>
              No previous conversations.
            </div>
          ) : (
            sessions.map(s => {
              const isActive = s.id === activeSessionId;
              return (
                <div
                  key={s.id}
                  onClick={() => loadSession(s.id)}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    padding: '10px 12px',
                    borderRadius: '8px',
                    marginBottom: '4px',
                    cursor: 'pointer',
                    backgroundColor: isActive ? '#1e293b' : 'transparent',
                    borderLeft: isActive ? '3px solid #3b82f6' : '3px solid transparent',
                    color: isActive ? '#fff' : '#cbd5e1',
                    transition: 'all 0.15s ease'
                  }}
                >
                  <div style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', fontSize: '13px', fontWeight: isActive ? '600' : '400', flex: 1, marginRight: '6px' }}>
                    {s.title}
                  </div>
                  
                  {/* Delete Conversation Action */}
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      setDeleteModalSession(s);
                    }}
                    title="Delete Conversation"
                    style={{
                      background: 'none',
                      border: 'none',
                      color: '#64748b',
                      cursor: 'pointer',
                      fontSize: '14px',
                      padding: '2px 4px',
                      borderRadius: '4px'
                    }}
                    onMouseEnter={(e) => e.target.style.color = '#ef4444'}
                    onMouseLeave={(e) => e.target.style.color = '#64748b'}
                  >
                    🗑️
                  </button>
                </div>
              );
            })
          )}
        </div>

        {/* Sidebar Footer */}
        <div style={{ padding: '12px 16px', borderTop: '1px solid #1e293b', fontSize: '11px', color: '#64748b', textAlign: 'center', flexShrink: 0 }}>
          Phase 6 • Universal Enterprise Assistant
        </div>
      </div>

      {/* MAIN CONTENT AREA */}
      <div className="ka-main">
        
        {/* Header Bar */}
        <div className="ka-header">
          <div style={{ minWidth: 0, flex: '1 1 200px' }}>
            <h2 style={{ margin: 0, fontSize: '17px', color: '#0f172a', fontWeight: '700', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
              {activeSessionTitle}
            </h2>
            <p style={{ margin: '2px 0 0 0', color: '#64748b', fontSize: '12px' }}>
              Evidence-Grounded Adaptive Intelligence • Local Phi-3.5 Mini (3.8B Q4)
            </p>
          </div>
          <div style={{ display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
            <span style={{ backgroundColor: '#e0f2fe', color: '#0369a1', padding: '6px 12px', borderRadius: '20px', fontSize: '12px', fontWeight: '600' }}>
              🤖 Active LLM: Phi-3.5 Mini (3.8B Q4)
            </span>
            <button
              onClick={handleReindex}
              disabled={reindexing}
              style={{ backgroundColor: '#2563eb', color: '#fff', border: 'none', padding: '8px 14px', borderRadius: '6px', fontSize: '13px', fontWeight: '600', cursor: 'pointer' }}
            >
              {reindexing ? 'Re-indexing...' : '⚡ Re-index Datasets'}
            </button>
          </div>
        </div>

        {/* MAIN WORKSPACE GRID: Conversation Stream + Grounded Console */}
        <div className="ka-workspace-grid">
          
          {/* Left Panel: Conversation Stream & Input */}
          <div style={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0, overflow: 'hidden', backgroundColor: '#fff', borderRight: '1px solid #e2e8f0' }}>
            
            {/* Messages Scroll Container */}
            <div className="ka-messages-pane">
              {messages.length === 0 ? (
                <div style={{ textAlign: 'center', color: '#94a3b8', marginTop: '100px' }}>
                  <div style={{ fontSize: '48px', marginBottom: '16px' }}>🔍</div>
                  <h3 style={{ margin: 0, color: '#334155', fontSize: '18px' }}>Ask Anything About Your Enterprise Datasets</h3>
                  <p style={{ fontSize: '13px', maxWidth: '460px', margin: '8px auto', color: '#64748b', lineHeight: '1.5' }}>
                    Ask questions across HR, Sales, Procurement, Annual Reports, SEC 10-Ks, NIST Policies, Internship Reports, and OCR Receipts.
                  </p>
                </div>
              ) : (
                messages.map((msg, idx) => {
                  const isSelected = Boolean(
                    msg.role === 'assistant' && activeMessage && (
                      (activeMessage.id && msg.id && activeMessage.id === msg.id) || activeMessage === msg
                    )
                  );
                  return (
                  <div key={msg.id || idx} style={{ marginBottom: '20px', display: 'flex', justifyContent: msg.role === 'user' ? 'flex-end' : 'flex-start' }}>
                    <div
                      className="ka-msg-bubble"
                      style={{
                        backgroundColor: msg.role === 'user' ? '#2563eb' : '#f1f5f9',
                        color: msg.role === 'user' ? '#fff' : '#0f172a',
                        padding: '12px 14px',
                        borderRadius: '12px',
                        boxShadow: '0 1px 2px rgba(0,0,0,0.04)',
                        cursor: msg.role === 'assistant' ? 'pointer' : 'default',
                        border: isSelected ? '2px solid #3b82f6' : '1px solid transparent'
                      }}
                    onClick={() => msg.role === 'assistant' && setActiveMessage(msg)}
                    >
                      <div style={{ fontWeight: '600', fontSize: '11px', marginBottom: '4px', opacity: 0.8, textTransform: 'uppercase' }}>
                        {msg.role === 'user' ? 'You' : 'Enterprise Knowledge Assistant'}
                      </div>
                      <div style={{ fontSize: '14px', lineHeight: '1.6', whiteSpace: 'pre-wrap' }}>
                        {renderFormattedText(msg.content)}
                      </div>

                      {msg.role === 'assistant' && (
                        <div style={{ marginTop: '8px', paddingTop: '8px', borderTop: '1px solid #cbd5e1', fontSize: '11px', color: '#64748b', display: 'flex', justifyContent: 'space-between' }}>
                          <span>Method: {msg.retrieval_method || 'HYBRID'}</span>
                          <span>Latency: {msg.latency_seconds || 0}s</span>
                        </div>
                      )}
                    </div>
                  </div>
                  );
                })
              )}
              {loading && (
                <div style={{ padding: '12px', color: '#64748b', fontStyle: 'italic', fontSize: '13px' }}>
                  Evaluating vector evidence & traversing Knowledge Graph...
                </div>
              )}
              <div ref={messagesEndRef} />
            </div>

            {/* Persistent Repository File Context Selector + Input Bar */}
            <div style={{ flexShrink: 0, padding: '10px 14px 14px 14px', backgroundColor: '#fff', borderTop: '1px solid #e2e8f0' }}>
              <div
                className="rounded-3 border mb-2"
                style={{
                  backgroundColor: activeFileContext ? '#f0fdf4' : '#f8fafc',
                  borderColor: activeFileContext ? '#bbf7d0' : '#e2e8f0',
                  padding: '8px 12px',
                }}
              >
                {/* Compact Header Row */}
                <div className="d-flex flex-wrap align-items-center justify-content-between gap-2">
                  <div className="d-flex align-items-center gap-2" style={{ minWidth: 0 }}>
                    <span className="fw-semibold small" style={{ color: '#198754', whiteSpace: 'nowrap' }}>
                      📂 Repository File Context
                    </span>
                    {!showFileSelector && activeFileContext && (
                      <span
                        className="small text-dark text-truncate"
                        style={{ maxWidth: '280px' }}
                        title={activeFileContext.display_path}
                      >
                        — {activeFileContext.title}
                      </span>
                    )}
                  </div>
                  <button
                    type="button"
                    className="btn btn-sm py-0 px-2 fw-semibold"
                    onClick={() => setShowFileSelector((prev) => !prev)}
                    style={{
                      backgroundColor: '#fff',
                      color: '#198754',
                      border: '1px solid #bbf7d0',
                      fontSize: '11px',
                    }}
                  >
                    {showFileSelector ? 'Hide Selector' : 'Select File'}
                  </button>
                </div>

                {/* Integrated Repository & Document Dropdown */}
                {showFileSelector && (
                  <div className="row g-2 align-items-end mt-1">
                    <div className="col-12 col-md-4" style={{ minWidth: 0 }}>
                      <label className="form-label mb-1 fw-semibold text-secondary" style={{ fontSize: '11px' }}>
                        Source Repository
                      </label>
                      <div className="nav nav-pills nav-fill bg-white p-1 rounded border" style={{ borderColor: '#cbd5e1' }}>
                        <button
                          type="button"
                          className={`nav-link py-1 px-2 fw-semibold ${repoType === 'personal' ? 'active text-white' : 'text-secondary'}`}
                          style={{
                            fontSize: '11px',
                            backgroundColor: repoType === 'personal' ? '#198754' : 'transparent',
                          }}
                          onClick={() => handleRepoTypeChange('personal')}
                          disabled={fileContextLoading}
                        >
                          👤 Personal Repo
                        </button>
                        <button
                          type="button"
                          className={`nav-link py-1 px-2 fw-semibold ${repoType === 'team' ? 'active text-white' : 'text-secondary'}`}
                          style={{
                            fontSize: '11px',
                            backgroundColor: repoType === 'team' ? '#198754' : 'transparent',
                          }}
                          onClick={() => handleRepoTypeChange('team')}
                          disabled={fileContextLoading}
                        >
                          👥 Team Repo
                        </button>
                      </div>
                    </div>

                    <div className="col-12 col-md-8" style={{ minWidth: 0 }}>
                      <label className="form-label mb-1 fw-semibold text-secondary" style={{ fontSize: '11px' }}>
                        Select Document ({repoType === 'personal' ? 'Personal Repository' : 'Team Repository'})
                      </label>
                      <div className="d-flex flex-column flex-sm-row gap-2" style={{ minWidth: 0 }}>
                        <input
                          type="search"
                          className="form-control form-control-sm"
                          placeholder="Search filename..."
                          value={docSearchQuery}
                          onChange={(e) => setDocSearchQuery(e.target.value)}
                          style={{ flex: '0 1 170px', minWidth: 0, fontSize: '12px' }}
                          aria-label="Filter repository documents by filename"
                        />
                        {loadingRepoDocs ? (
                          <div
                            className="form-control form-control-sm text-muted d-flex align-items-center"
                            style={{ flex: 1, minWidth: 0, fontSize: '12px' }}
                          >
                            Loading {repoType === 'personal' ? 'Personal' : 'Team'} documents...
                          </div>
                        ) : repoDocsError ? (
                          <div className="d-flex align-items-center gap-2 flex-grow-1" style={{ minWidth: 0 }}>
                            <span className="text-danger small text-truncate" style={{ minWidth: 0 }}>{repoDocsError}</span>
                            <button
                              type="button"
                              className="btn btn-sm btn-outline-success py-0 px-2 flex-shrink-0"
                              style={{ fontSize: '11px' }}
                              onClick={() => fetchRepoDocuments(repoType)}
                            >
                              Retry
                            </button>
                          </div>
                        ) : (() => {
                          const q = docSearchQuery.trim().toLowerCase();
                          const filteredDocs = q
                            ? repoDocs.filter(
                                (d) =>
                                  (d.title || '').toLowerCase().includes(q) ||
                                  (d.logical_path || '').toLowerCase().includes(q)
                              )
                            : repoDocs;
                          const selectedId =
                            activeFileContext && activeFileContext.repository_type === repoType
                              ? String(activeFileContext.document_id || '')
                              : '';

                          return (
                            <select
                              className="form-select form-select-sm text-dark"
                              value={selectedId}
                              onChange={(e) => handleSelectRepoDocument(e.target.value)}
                              disabled={fileContextLoading || filteredDocs.length === 0}
                              style={{ flex: 1, minWidth: 0, maxWidth: '100%', fontSize: '12px' }}
                              aria-label="Select repository document"
                            >
                              {filteredDocs.length === 0 ? (
                                <option value="">
                                  {repoDocs.length === 0
                                    ? `No documents found in ${repoType === 'personal' ? 'Personal' : 'Team'} Repository`
                                    : `No matching documents for "${docSearchQuery.trim()}"`}
                                </option>
                              ) : (
                                <>
                                  <option value="">
                                    -- Choose a document ({filteredDocs.length} available) --
                                  </option>
                                  {filteredDocs.map((doc) => {
                                    const ext = getFileTypeLabel(doc.title);
                                    return (
                                      <option key={doc.id} value={String(doc.id)} title={doc.logical_path || doc.title}>
                                        [{ext}] {doc.title}
                                      </option>
                                    );
                                  })}
                                </>
                              )}
                            </select>
                          );
                        })()}
                      </div>
                    </div>
                  </div>
                )}

                {/* Selected Document Display Below Dropdown */}
                {activeFileContext && (
                  <div
                    className="d-flex flex-wrap align-items-center justify-content-between gap-2 mt-2 pt-2"
                    style={{ borderTop: '1px solid #bbf7d0' }}
                  >
                    <div className="d-flex flex-wrap align-items-center gap-2" style={{ minWidth: 0, flex: '1 1 200px' }}>
                      <span
                        className="badge fw-semibold flex-shrink-0"
                        style={{ backgroundColor: '#198754', color: '#fff', fontSize: '10px' }}
                      >
                        {activeFileContext.repository_type === 'personal' ? 'Personal Repo' : 'Team Repo'}
                      </span>
                      <span
                        className="badge bg-white border text-success fw-bold flex-shrink-0"
                        style={{ borderColor: '#bbf7d0', fontSize: '10px' }}
                      >
                        {getFileTypeLabel(activeFileContext.title)}
                      </span>
                      <span
                        className="small fw-semibold text-dark"
                        style={{ minWidth: 0, overflowWrap: 'anywhere' }}
                        title={activeFileContext.display_path}
                      >
                        {activeFileContext.display_path || activeFileContext.title}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={handleClearFileContext}
                      disabled={fileContextLoading}
                      className="btn btn-sm py-0 px-2 fw-semibold flex-shrink-0"
                      style={{
                        backgroundColor: '#fff',
                        color: '#dc2626',
                        border: '1px solid #fecaca',
                        fontSize: '11px',
                      }}
                    >
                      {fileContextLoading ? 'Updating...' : 'Remove'}
                    </button>
                  </div>
                )}
              </div>

              {fileContextError && (
                <div style={{ marginBottom: '8px', fontSize: '12px', color: '#dc2626', backgroundColor: '#fef2f2', border: '1px solid #fecaca', padding: '6px 10px', borderRadius: '6px' }}>
                  {fileContextError}
                </div>
              )}

              <form onSubmit={handleSendQuery} style={{ display: 'flex', gap: '12px' }}>
                <input
                  type="text"
                  placeholder={activeFileContext ? `Ask a question about ${activeFileContext.title}...` : 'Ask an enterprise question across authorized files...'}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  style={{ flex: 1, minWidth: 0, padding: '12px 16px', borderRadius: '8px', border: '1px solid #cbd5e1', fontSize: '14px', outline: 'none' }}
                />
                <button
                  type="submit"
                  disabled={loading}
                  className="flex-shrink-0"
                  style={{ backgroundColor: '#198754', color: '#fff', border: 'none', padding: '12px 22px', borderRadius: '8px', fontWeight: '600', fontSize: '14px', cursor: 'pointer' }}
                >
                  {loading ? 'Thinking...' : 'Send'}
                </button>
              </form>
            </div>
          </div>

          {/* Right Panel: Grounded Explanation Console */}
          <div style={{ display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0, overflow: 'hidden', backgroundColor: '#fff', padding: '20px' }}>
            <h3 style={{ margin: '0 0 14px 0', fontSize: '15px', color: '#0f172a', flexShrink: 0 }}>
              Grounded Response Console {activeMessage?.query_text ? `— "${activeMessage.query_text.substring(0, 25)}..."` : ''}
            </h3>

            {/* Module Navigation Tabs */}
            <div style={{ display: 'flex', borderBottom: '1px solid #e2e8f0', marginBottom: '14px', flexShrink: 0 }}>
              {[
                { id: 'answer', label: 'Answer' },
                { id: 'evidence', label: 'Evidence & Sources' },
                { id: 'graph', label: 'KG Path' }
              ].map(tab => (
                <button
                  key={tab.id}
                  onClick={() => setActiveTab(tab.id)}
                  style={{
                    flex: 1,
                    padding: '8px 2px',
                    border: 'none',
                    borderBottom: activeTab === tab.id ? '2px solid #2563eb' : 'none',
                    color: activeTab === tab.id ? '#2563eb' : '#64748b',
                    fontWeight: activeTab === tab.id ? '600' : '400',
                    fontSize: '12px',
                    cursor: 'pointer',
                    backgroundColor: 'transparent'
                  }}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            {/* Tab Contents Container */}
            <div style={{ flex: 1, minHeight: 0, overflowY: 'auto' }}>
              {!activeMessage ? (
                <p style={{ color: '#94a3b8', fontSize: '13px', textAlign: 'center', marginTop: '100px' }}>
                  Select an assistant response to inspect grounded answer depth, evidence, and KG paths.
                </p>
              ) : (
                <>
                  {/* TAB 1: ANSWER DEPTH SELECTOR */}
                  {activeTab === 'answer' && (
                    <div>
                      <div style={{ display: 'flex', gap: '4px', marginBottom: '14px', backgroundColor: '#f1f5f9', padding: '4px', borderRadius: '8px' }}>
                        {[
                          { key: 'direct', label: 'Direct Answer' },
                          { key: 'detailed', label: 'Detailed' },
                          { key: 'indepth', label: 'In-depth' },
                          { key: 'comprehensive', label: 'Comprehensive' }
                        ].map(d => (
                          <button
                            key={d.key}
                            onClick={() => setAnswerDepth(d.key)}
                            style={{
                              flex: 1,
                              padding: '6px 2px',
                              borderRadius: '6px',
                              border: 'none',
                              fontSize: '11px',
                              fontWeight: '600',
                              cursor: 'pointer',
                              backgroundColor: answerDepth === d.key ? '#fff' : 'transparent',
                              color: answerDepth === d.key ? '#2563eb' : '#64748b',
                              boxShadow: answerDepth === d.key ? '0 1px 2px rgba(0,0,0,0.08)' : 'none'
                            }}
                          >
                            {d.label}
                          </button>
                        ))}
                      </div>

                      <div style={{ fontSize: '13px', color: '#334155', lineHeight: '1.6', whiteSpace: 'pre-wrap' }}>
                        {(() => {
                          const depthKeyMap = {
                            direct: 'level_1',
                            detailed: 'level_2',
                            indepth: 'level_3',
                            comprehensive: 'level_4',
                          };
                          const lvlKey = depthKeyMap[answerDepth];
                          if (!lvlKey) return null;
                          const lvlText = renderText(activeMessage.response_levels?.[lvlKey]) || activeMessage.content;
                          return (
                            <div style={{ fontWeight: answerDepth === 'direct' ? '500' : 'normal', color: answerDepth === 'direct' ? '#0f172a' : '#1e293b', margin: 0 }}>
                              {renderFormattedText(lvlText)}
                            </div>
                          );
                        })()}
                      </div>

                      <div style={{ marginTop: '20px', paddingTop: '12px', borderTop: '1px solid #e2e8f0', fontSize: '12px', color: '#64748b' }}>
                        <div>Intent Category: <strong>{activeMessage.intent_category}</strong></div>
                        <div>Retrieval Strategy: <strong>{activeMessage.retrieval_method}</strong></div>
                      </div>
                    </div>
                  )}

                  {/* TAB 2: EVIDENCE & SOURCES */}
                  {activeTab === 'evidence' && (
                    <div>
                      <h4 style={{ margin: '0 0 10px 0', color: '#1e293b', fontSize: '13px' }}>Claim-to-Evidence Traceability</h4>
                      {activeMessage.claims_mapping && activeMessage.claims_mapping.length > 0 && (
                        <div style={{ marginBottom: '14px' }}>
                          {activeMessage.claims_mapping.map((cMap, idx) => (
                            <div key={idx} style={{ backgroundColor: '#eff6ff', border: '1px solid #bfdbfe', padding: '10px', borderRadius: '8px', marginBottom: '8px' }}>
                              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '4px' }}>
                                <span style={{ fontSize: '10px', fontWeight: '700', color: '#1e40af', backgroundColor: '#dbeafe', padding: '2px 6px', borderRadius: '4px' }}>
                                  {cMap.claim_type || 'GROUNDED_CLAIM'}
                                </span>
                                <span style={{ fontSize: '10px', color: '#3b82f6', fontWeight: '600' }}>
                                  Confidence: {cMap.confidence || '95.0%'}
                                </span>
                              </div>
                              <div style={{ fontSize: '12px', fontWeight: '600', color: '#1e293b', marginBottom: '4px' }}>
                                Claim: {cMap.claim}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}

                      <h5 style={{ margin: '10px 0 6px 0', color: '#475569', fontSize: '12px' }}>Retrieved Evidence Chunks</h5>
                      {(!activeMessage.evidence_chunks || activeMessage.evidence_chunks.length === 0) ? (
                        <p style={{ fontSize: '12px', color: '#94a3b8' }}>No direct evidence chunks available for this query.</p>
                      ) : (
                        activeMessage.evidence_chunks.map((chunk, i) => (
                          <div key={i} style={{ backgroundColor: '#f8fafc', border: '1px solid #e2e8f0', padding: '10px', borderRadius: '8px', marginBottom: '10px' }}>
                            <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11px', fontWeight: '600', color: '#2563eb' }}>
                              <span>{chunk.evidence_id ? `[${chunk.evidence_id}] ${chunk.title || 'Evidence'}` : (chunk.title || 'Evidence')}</span>
                              <span style={{ backgroundColor: '#dbeafe', color: '#1e40af', padding: '2px 6px', borderRadius: '10px', fontSize: '10px' }}>
                                {chunk.source_type || 'DOCUMENT'} • {chunk.confidence || '100%'}
                              </span>
                            </div>
                            <p style={{ fontSize: '11px', color: '#334155', margin: '6px 0 0 0', backgroundColor: '#fff', padding: '8px', borderRadius: '6px', border: '1px dashed #cbd5e1', maxHeight: '160px', overflowY: 'auto' }}>
                              {chunk.text}
                            </p>
                          </div>
                        ))
                      )}
                    </div>
                  )}

                  {/* TAB 3: KG PATH */}
                  {activeTab === 'graph' && (
                    <div>
                      <h4 style={{ margin: '0 0 10px 0', color: '#1e293b', fontSize: '13px' }}>Universal Knowledge Graph Path</h4>
                      {(!activeMessage.kg_path || activeMessage.kg_path.length === 0) ? (
                        <div style={{ backgroundColor: '#f8fafc', border: '1px solid #e2e8f0', padding: '12px', borderRadius: '8px', color: '#64748b', fontSize: '12px' }}>
                          No Knowledge Graph relationship was identified for this query.
                        </div>
                      ) : (
                        activeMessage.kg_path.map((path, i) => (
                          <div key={i} style={{ backgroundColor: '#f0fdf4', border: '1px solid #bbf7d0', padding: '12px', borderRadius: '8px', marginBottom: '10px' }}>
                            {path.source_entity && path.target_entity ? (
                              <div style={{ display: 'flex', alignItems: 'center', gap: '6px', flexWrap: 'wrap', marginBottom: '6px' }}>
                                <span style={{ backgroundColor: '#dcfce7', color: '#166534', padding: '2px 6px', borderRadius: '4px', fontSize: '11px', fontWeight: '600' }}>
                                  {path.source_entity}
                                </span>
                                <span style={{ backgroundColor: '#166534', color: '#fff', padding: '2px 4px', borderRadius: '4px', fontSize: '10px', fontWeight: '700' }}>
                                  --[{path.relationship || 'RELATED_TO'}]--&gt;
                                </span>
                                <span style={{ backgroundColor: '#dcfce7', color: '#166534', padding: '2px 6px', borderRadius: '4px', fontSize: '11px', fontWeight: '600' }}>
                                  {path.target_entity}
                                </span>
                              </div>
                            ) : (
                              <div style={{ fontWeight: '700', fontSize: '12px', color: '#166534', marginBottom: '4px' }}>
                                {path.path_string || 'Entity Connection'}
                              </div>
                            )}
                          </div>
                        ))
                      )}
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* DELETE CONFIRMATION MODAL */}
      {deleteModalSession && (
        <div style={{ position: 'fixed', top: 0, left: 0, right: 0, bottom: 0, backgroundColor: 'rgba(0,0,0,0.5)', display: 'flex', justifyContent: 'center', alignItems: 'center', zIndex: 1000 }}>
          <div className="ka-modal-card">
            <h3 style={{ margin: '0 0 12px 0', color: '#0f172a', fontSize: '16px' }}>
              Delete Conversation?
            </h3>
            <p style={{ margin: '0 0 20px 0', color: '#64748b', fontSize: '13px', lineHeight: '1.5' }}>
              Are you sure you want to delete <strong>"{deleteModalSession.title}"</strong>?
              This will remove the chat message history from your workspace. Source documents, FAISS index, and Knowledge Graph entities will remain intact.
            </p>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '12px' }}>
              <button
                onClick={() => setDeleteModalSession(null)}
                style={{ backgroundColor: '#f1f5f9', color: '#475569', border: 'none', padding: '8px 16px', borderRadius: '6px', fontWeight: '600', fontSize: '13px', cursor: 'pointer' }}
              >
                Cancel
              </button>
              <button
                onClick={handleDeleteSessionConfirm}
                style={{ backgroundColor: '#ef4444', color: '#fff', border: 'none', padding: '8px 16px', borderRadius: '6px', fontWeight: '600', fontSize: '13px', cursor: 'pointer' }}
              >
                Delete
              </button>
            </div>
          </div>
        </div>
      )}

    </div>
  );
}
