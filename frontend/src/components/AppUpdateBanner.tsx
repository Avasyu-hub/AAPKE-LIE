// src/components/AppUpdateBanner.tsx
// Shows when the Android app has an update: either new screens are ready (no reinstall), or a new
// APK is needed. The website updates itself and never shows this.
import React, { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useLocation } from 'react-router-dom';
import { Download, RefreshCw, X } from 'lucide-react';
import { applyNow, checkForUpdate, markAppReady, UpdateState } from '../utils/appUpdate';

export const AppUpdateBanner: React.FC = () => {
  const { t } = useTranslation();
  const { pathname } = useLocation();
  const [state, setState] = useState<UpdateState>({ kind: 'none' });
  const [hidden, setHidden] = useState(false);

  useEffect(() => {
    void markAppReady().then(() => checkForUpdate()).then(setState);
  }, []);

  if (state.kind === 'none' || hidden) return null;
  const onHome = pathname === '/';

  return (
    <div
      role="status"
      style={{
        display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap', padding: '10px 16px',
        background: state.kind === 'apk' ? '#fff4e5' : '#e8f5ee', borderBottom: '1px solid #ddd',
        fontSize: '0.95rem', fontWeight: 600,
      }}
    >
      {state.kind === 'apk' ? <Download size={18} /> : <RefreshCw size={18} />}
      <span style={{ flex: 1, minWidth: 200 }}>
        {state.kind === 'apk' ? t('update.apk_available') : t('update.ready')}
      </span>
      {state.kind === 'apk' && (
        <a className="btn btn-primary" href={state.apkUrl} target="_blank" rel="noreferrer" style={{ minHeight: 40 }}>
          {t('update.download')}
        </a>
      )}
      {state.kind === 'ready' && onHome && (
        <button className="btn btn-primary" style={{ minHeight: 40 }} onClick={() => void applyNow()}>
          {t('update.restart_now')}
        </button>
      )}
      <button aria-label={t('update.later')} title={t('update.later')} onClick={() => setHidden(true)}
        style={{ background: 'none', border: 'none', cursor: 'pointer', padding: 6 }}>
        <X size={18} />
      </button>
    </div>
  );
};
