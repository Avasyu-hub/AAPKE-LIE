// src/App.tsx
import React, { useEffect } from 'react';
import { Routes, Route } from 'react-router-dom';
import TopNav from './components/TopNav';
import Footer from './components/Footer';
import Home from './pages/Home';
import Claim from './pages/Claim';
import Track from './pages/Track';
import Official from './pages/Official';
import Prepare from './pages/Prepare';
import Mesh from './pages/Mesh';
import Confirm from './pages/Confirm';
import PostScheme from './pages/PostScheme';
import { OfflineBanner } from './components/OfflineBanner';
import { AppUpdateBanner } from './components/AppUpdateBanner';
import { A11yProvider } from './utils/accessibility';
import { prepareRelay } from './api/client';

const App: React.FC = () => {
  useEffect(() => {
    // Installed app: keep the relief office key fresh so the phone-to-phone relay works offline.
    void prepareRelay();
    const again = () => void prepareRelay();
    window.addEventListener('online', again);
    return () => window.removeEventListener('online', again);
  }, []);

  return (
    <A11yProvider>
      <div className="app-container" style={{ minHeight: '100vh', display: 'flex', flexDirection: 'column' }}>
        <OfflineBanner />
        <AppUpdateBanner />
        <TopNav />
        <main style={{ flex: 1 }}>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/claim/*" element={<Claim />} />
            <Route path="/track" element={<Track />} />
            <Route path="/official" element={<Official />} />
            <Route path="/prepare" element={<Prepare />} />
            <Route path="/mesh" element={<Mesh />} />
            <Route path="/confirm/:token" element={<Confirm />} />
            <Route path="/post-scheme" element={<PostScheme />} />
          </Routes>
        </main>
        <Footer />
      </div>
    </A11yProvider>
  );
};

export default App;
