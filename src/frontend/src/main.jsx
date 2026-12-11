import React, { Suspense, lazy, useState, useEffect } from 'react';
import ReactDOM from 'react-dom/client';
import App from './App.jsx';
import { AuthProvider } from './contexts/AuthContext.jsx';
import './index.css';

const ObservabilityPage = lazy(() => import('./pages/ObservabilityPage.jsx'));

function Root() {
  const [currentPath, setCurrentPath] = useState(() => {
    return window.location.pathname + window.location.hash;
  });

  useEffect(() => {
    const handleLocationChange = () => {
      setCurrentPath(window.location.pathname + window.location.hash);
    };

    window.addEventListener('popstate', handleLocationChange);
    window.addEventListener('hashchange', handleLocationChange);

    return () => {
      window.removeEventListener('popstate', handleLocationChange);
      window.removeEventListener('hashchange', handleLocationChange);
    };
  }, []);

  const isTelemetry =
    currentPath.startsWith('/telemetry') ||
    currentPath.startsWith('/observability') ||
    currentPath.includes('#/telemetry') ||
    currentPath.includes('#/observability');

  if (isTelemetry) {
    return (
      <Suspense fallback={<div className="loading-screen">Loading telemetry...</div>}>
        <ObservabilityPage />
      </Suspense>
    );
  }

  return <App />;
}

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <AuthProvider>
      <Root />
    </AuthProvider>
  </React.StrictMode>
);
