import React, { useState, useEffect, useRef, useCallback } from 'react';
import {
  LuLayoutDashboard,
  LuFolderOpen,
  LuUsers,
  LuShieldCheck,
  LuTriangleAlert,
  LuBot,
  LuSlidersHorizontal,
  LuLogOut,
  LuLayers,
  LuMenu,
  LuX,
} from 'react-icons/lu';

const NAV_ITEMS = [
  { id: 'dashboard', label: 'Dashboard', fullLabel: 'Dashboard', Icon: LuLayoutDashboard },
  { id: 'repository', label: 'Repository', fullLabel: 'Enterprise Data Repository', Icon: LuFolderOpen },
  { id: 'employees', label: 'Directory', fullLabel: 'Employee Directory', Icon: LuUsers },
  { id: 'explainability', label: 'Data Quality', fullLabel: 'Data Quality Report', Icon: LuShieldCheck },
  { id: 'conflicts', label: 'Conflicts', fullLabel: 'Check Data Conflicts', Icon: LuTriangleAlert },
  { id: 'knowledge-assistant', label: 'AI Assistant', fullLabel: 'Phase 5 Knowledge Assistant', Icon: LuBot },
  { id: 'policy-simulator', label: 'Policy Simulator', fullLabel: 'Policy Simulator', Icon: LuSlidersHorizontal, isFeatured: true },
];

const AppNavbar = ({ activeTab, onSelectTab, user, onLogout }) => {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [forceCompact, setForceCompact] = useState(false);
  const headerInnerRef = useRef(null);
  const brandRef = useRef(null);
  const navRef = useRef(null);
  const rightRef = useRef(null);
  const navRequiredWidthRef = useRef(0);

  const checkOverflow = useCallback(() => {
    const inner = headerInnerRef.current;
    const brand = brandRef.current;
    const nav = navRef.current;
    const right = rightRef.current;
    if (!inner || !brand || !nav || !right) return;

    if (nav.scrollWidth > 0) {
      navRequiredWidthRef.current = nav.scrollWidth;
    }

    if (window.innerWidth < 1280) {
      setForceCompact(true);
      return;
    }

    const navNeeded = navRequiredWidthRef.current || 860;
    const available = inner.clientWidth - 40;
    const needed = brand.offsetWidth + navNeeded + right.offsetWidth + 32;
    setForceCompact(needed > available);
  }, []);

  useEffect(() => {
    checkOverflow();
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(checkOverflow) : null;
    if (ro && headerInnerRef.current) ro.observe(headerInnerRef.current);
    window.addEventListener('resize', checkOverflow);
    return () => {
      if (ro) ro.disconnect();
      window.removeEventListener('resize', checkOverflow);
    };
  }, [checkOverflow, user?.username, user?.role]);

  const handleSelect = (tabId) => {
    onSelectTab(tabId);
    setMobileOpen(false);
  };

  useEffect(() => {
    if (!mobileOpen) {
      document.body.style.overflow = '';
      return;
    }
    document.body.style.overflow = 'hidden';
    const handleKeyDown = (e) => {
      if (e.key === 'Escape') {
        setMobileOpen(false);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      document.body.style.overflow = '';
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [mobileOpen]);

  return (
    <>
      <header className={`edip-navbar sticky-top ${forceCompact ? 'is-compact-mode' : ''}`}>
        <div className="edip-navbar-inner" ref={headerInnerRef}>
          {/* Brand / Logo */}
          <button
            ref={brandRef}
            type="button"
            className="edip-brand-btn"
            onClick={() => handleSelect('dashboard')}
            aria-label="Enterprise AI Platform Home"
          >
            <span className="edip-brand-mark" aria-hidden="true">
              <LuLayers size={20} strokeWidth={2.2} />
            </span>
            <span className="edip-brand-text">
              <span className="edip-brand-title">Enterprise AI</span>
              <span className="edip-brand-subtitle">Platform</span>
            </span>
          </button>

          {/* Desktop Navigation (automatically hides via CSS or forceCompact before any overlap) */}
          <nav className="edip-nav-links" ref={navRef} aria-label="Primary Navigation">
            {NAV_ITEMS.map(({ id, label, fullLabel, Icon, isFeatured }) => {
              const isActive = activeTab === id;
              return (
                <button
                  key={id}
                  type="button"
                  title={fullLabel}
                  aria-current={isActive ? 'page' : undefined}
                  className={`edip-nav-item ${isActive ? 'is-active' : ''} ${isFeatured ? 'is-featured' : ''}`}
                  onClick={() => handleSelect(id)}
                >
                  <Icon className="edip-nav-icon" size={18} strokeWidth={2} aria-hidden="true" />
                  <span className="edip-nav-label">{label}</span>
                </button>
              );
            })}
          </nav>

          {/* Right Controls: Account Bar + Hamburger */}
          <div className="edip-right-controls" ref={rightRef}>
            <div className="edip-account-bar">
              {user?.role && (
                <span className="edip-role-badge" title={`Signed in as ${user.role}`}>
                  {user.role}
                </span>
              )}
              {user?.username && (
                <span className="edip-username" title={user.username}>
                  {user.username}
                </span>
              )}
              <button
                type="button"
                onClick={onLogout}
                className="edip-logout-btn"
                aria-label="Logout"
              >
                <LuLogOut size={17} strokeWidth={2} aria-hidden="true" />
                <span>Logout</span>
              </button>
            </div>

            <button
              type="button"
              className="edip-hamburger-btn"
              aria-label={mobileOpen ? 'Close navigation menu' : 'Open navigation menu'}
              aria-expanded={mobileOpen}
              aria-controls="edip-mobile-drawer"
              onClick={() => setMobileOpen((prev) => !prev)}
            >
              {mobileOpen ? <LuX size={22} strokeWidth={2.2} aria-hidden="true" /> : <LuMenu size={22} strokeWidth={2.2} aria-hidden="true" />}
            </button>
          </div>
        </div>
      </header>

      {/* Responsive Slide-Out Drawer */}
      {mobileOpen && (
        <div
          className="edip-drawer-backdrop"
          onClick={() => setMobileOpen(false)}
          aria-hidden="true"
        />
      )}
      <aside
        id="edip-mobile-drawer"
        className={`edip-mobile-drawer ${mobileOpen ? 'is-open' : ''}`}
        aria-label="Mobile Navigation"
        aria-hidden={!mobileOpen}
      >
        <div className="edip-drawer-header">
          <div className="d-flex align-items-center gap-2">
            <span className="edip-brand-mark" aria-hidden="true">
              <LuLayers size={19} strokeWidth={2.2} />
            </span>
            <span className="fw-bold text-dark" style={{ fontSize: '1.05rem' }}>
              Enterprise AI Platform
            </span>
          </div>
          <button
            type="button"
            className="edip-drawer-close"
            onClick={() => setMobileOpen(false)}
            aria-label="Close navigation menu"
          >
            <LuX size={20} strokeWidth={2.2} aria-hidden="true" />
          </button>
        </div>

        <nav className="edip-drawer-nav" aria-label="Mobile Links">
          {NAV_ITEMS.map(({ id, fullLabel, Icon, isFeatured }) => {
            const isActive = activeTab === id;
            return (
              <button
                key={id}
                type="button"
                aria-current={isActive ? 'page' : undefined}
                className={`edip-drawer-item ${isActive ? 'is-active' : ''} ${isFeatured ? 'is-featured' : ''}`}
                onClick={() => handleSelect(id)}
              >
                <Icon size={19} strokeWidth={2} aria-hidden="true" />
                <span>{fullLabel}</span>
              </button>
            );
          })}
        </nav>

        <div className="edip-drawer-footer">
          <div className="d-flex align-items-center justify-content-between gap-2 mb-3">
            <div className="d-flex flex-column min-w-0">
              <span className="text-secondary" style={{ fontSize: '0.78rem' }}>Signed in as</span>
              <span className="fw-semibold text-dark text-truncate" style={{ fontSize: '0.95rem' }}>
                {user?.username || 'User'}
              </span>
            </div>
            {user?.role && (
              <span className="edip-role-badge flex-shrink-0">{user.role}</span>
            )}
          </div>
          <button
            type="button"
            onClick={() => {
              setMobileOpen(false);
              onLogout();
            }}
            className="btn btn-outline-danger w-100 d-flex align-items-center justify-content-center gap-2 fw-semibold"
            style={{ minHeight: '44px' }}
          >
            <LuLogOut size={18} strokeWidth={2} aria-hidden="true" />
            <span>Logout</span>
          </button>
        </div>
      </aside>
    </>
  );
};

export default AppNavbar;
