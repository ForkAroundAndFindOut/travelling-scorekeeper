import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { api, ApiError } from './api';
import { Workspace, type View } from './workspace';
import { tailscaleAccess } from './hosting';
import './app.css';

type Session = { authenticated: boolean; mode: 'fixture' | 'private' };
const views: ReadonlyArray<{ id: View; title: string }> = [
  { id: 'discovery', title: 'Discover' },
  { id: 'itinerary', title: 'My routes' },
  { id: 'comparison', title: 'Compare' },
  { id: 'finance', title: 'Compensation' },
];
const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });

function WorkspaceNavigation({ view, onNavigate }: { view: View; onNavigate: (view: View) => void }) {
  const breakpoint = '(min-width: 60rem)';
  const [desktop, setDesktop] = useState(() => matchMedia(breakpoint).matches);
  const [open, setOpen] = useState(false);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  const expanded = open || (desktop && !dismissed && (hovered || focused));

  useEffect(() => {
    const media = matchMedia(breakpoint);
    const update = () => {
      setDesktop(media.matches);
      setOpen(false);
      setHovered(false);
    };
    media.addEventListener('change', update);
    return () => media.removeEventListener('change', update);
  }, [breakpoint]);

  function close() {
    setOpen(false);
    setDismissed(true);
  }

  return <div className="sk-menu" data-expanded={expanded}
    onPointerEnter={event => {
      if (event.pointerType === 'mouse') setHovered(true);
    }}
    onPointerLeave={() => {
      setHovered(false);
      if (!focused) setDismissed(false);
    }}
    onFocus={() => {
      setFocused(true);
      if (document.activeElement !== trigger.current) setDismissed(false);
    }}
    onBlur={event => {
      if (event.currentTarget.contains(event.relatedTarget)) return;
      setFocused(false);
      if (!hovered) setDismissed(false);
      if (!desktop) setOpen(false);
    }}
    onKeyDown={event => {
      if (event.key !== 'Escape' || !expanded) return;
      event.stopPropagation();
      trigger.current?.focus();
      close();
    }}>
    <button className="sk-menu-button" type="button" ref={trigger}
      aria-expanded={expanded} aria-controls="workspace-navigation"
      onClick={() => {
        if (open) close();
        else { setOpen(true); setDismissed(false); }
      }}>
      <span className="sk-menu-icon" aria-hidden="true" /><span className="sk-menu-label">Menu</span>
    </button>
    <nav className="sk-nav" id="workspace-navigation" aria-label="Workspace">
      {views.map(({ id, title }) => (
        <button key={id} type="button" aria-current={view === id ? 'page' : undefined}
          onClick={() => { close(); onNavigate(id); }}>
          <span className={`sk-nav-icon sk-nav-icon--${id}`} aria-hidden="true" />
          <span className="sk-menu-label">{title}</span>
        </button>
      ))}
    </nav>
  </div>;
}

function LoginForm({ onSuccess }: { onSuccess: () => void }) {
  const [error, setError] = useState('');
  const [pending, setPending] = useState(false);
  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const token = new FormData(form).get('token');
    setPending(true);
    setError('');
    try {
      await api<Session>('/session', { method: 'POST', body: JSON.stringify({ token }) });
      onSuccess();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Sign-in failed');
    } finally {
      form.reset();
      setPending(false);
    }
  }
  return (
    <main className="sk-account" id="main-content">
      <h1>Sign in</h1>
      <form onSubmit={signIn}>
        <label htmlFor="access-token">Access token</label>
        <input id="access-token" name="token" type="password" autoComplete="current-password" required />
        <button disabled={pending}>{pending ? 'Signing in…' : 'Sign in'}</button>
        {error && <p role="alert">{error}</p>}
      </form>
    </main>
  );
}

function App() {
  const [view, setView] = useState<View>('discovery');
  const session = useQuery({ queryKey: ['session'], queryFn: () => api<Session>('/session') });
  const authenticated = session.isSuccess;
  function navigate(next: View) {
    setView(next);
    requestAnimationFrame(() => {
      const main = document.getElementById('main-content');
      main?.focus({ preventScroll: true });
      window.scrollTo({ top: 0 });
    });
  }
  let content: ReactNode;
  if (session.isPending) {
    content = <main id="main-content" className="sk-account"><p role="status">Checking your session…</p></main>;
  } else if (!tailscaleAccess && session.error instanceof ApiError && session.error.status === 401) {
    content = <LoginForm onSuccess={() => void session.refetch()} />;
  } else if (session.error) {
    content = <main id="main-content" className="sk-account">
      <p role="alert">{tailscaleAccess && session.error instanceof ApiError && [401, 403].includes(session.error.status)
        ? 'Access is unavailable. Connect to Tailscale with the authorized account and try again.'
        : 'The planning server is unavailable.'}</p>
      <button onClick={() => void session.refetch()}>Try again</button>
    </main>;
  } else {
    content = <main className="sk-main" id="main-content" tabIndex={-1}>
      <Workspace view={view} setView={navigate} fixture={session.data.mode === 'fixture'} />
    </main>;
  }
  return <>
    <a href="#main-content" className="sk-skip">Skip to workspace</a>
    <header className="sk-header">
      <div className="sk-brand-group">
        <div className="sk-brand">Travelling Scorekeeper</div>
        {session.data?.mode === 'fixture' && <span className="sk-mode">Synthetic data</span>}
      </div>
      {authenticated && <WorkspaceNavigation view={view} onNavigate={navigate} />}
      {!tailscaleAccess && session.data?.mode === 'private' && <button className="sk-logout" onClick={async () => {
        await api('/session', { method: 'DELETE' });
        queryClient.removeQueries({ predicate: query => query.queryKey[0] !== 'session' });
        await session.refetch();
      }}>Sign out</button>}
    </header>
    {content}
  </>;
}

const root = document.getElementById('root');
if (!root) throw new Error('Missing workspace root');
createRoot(root).render(<QueryClientProvider client={queryClient}><App /></QueryClientProvider>);
