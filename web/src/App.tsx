import { Navigate, Route, Routes } from 'react-router-dom';
import { AppStateProvider } from '@/store/AppState';
import { LocaleProvider } from '@/i18n/LocaleProvider';
import Dashboard from '@/pages/Dashboard';
import Editor from '@/pages/Editor';
import Timeline from '@/pages/Timeline';
import TimelineErrorBoundary from '@/components/TimelineErrorBoundary';
import Voices from '@/pages/Voices';
import VoiceEditor from '@/pages/VoiceEditor';
import Queue from '@/pages/Queue';
import XaiSettingsPage from '@/pages/XaiSettings';
import CharacterProfile from '@/pages/CharacterProfile';
import VoiceSetup from '@/pages/VoiceSetup';
import ImportWizard from '@/pages/ImportWizard';
import MarkupDiff from '@/pages/MarkupDiff';
import AboutFlow from '@/pages/AboutFlow';
import DevAudioPage from '@/audio/DevAudioPage';
import UpdateBanner from '@/components/UpdateBanner';

export default function App() {
  return (
    <AppStateProvider>
      <LocaleProvider>
      <UpdateBanner />
      <Routes>
        <Route path="/" element={<Dashboard />} />
        <Route path="/import" element={<ImportWizard />} />
        <Route path="/voices" element={<Voices />} />
        <Route path="/voices/new" element={<VoiceEditor />} />
        <Route path="/voices/edit/:voiceId" element={<VoiceEditor />} />
        <Route path="/queue" element={<Queue />} />
        <Route path="/settings" element={<XaiSettingsPage />} />
        <Route path="/about" element={<AboutFlow />} />
        <Route path="/project/:id" element={<Editor />} />
        <Route path="/project/:id/preview" element={<Editor mode="preview" />} />
        <Route path="/project/:id/diff" element={<MarkupDiff />} />
        <Route path="/project/:id/timeline" element={<TimelineErrorBoundary><Timeline /></TimelineErrorBoundary>} />
        <Route path="/project/:id/character/:charId" element={<CharacterProfile />} />
        <Route path="/project/:id/voices" element={<VoiceSetup />} />
        {import.meta.env.VITE_DEV_ROUTES === '1' && <Route path="/dev/audio/:id" element={<DevAudioPage />} />}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      </LocaleProvider>
    </AppStateProvider>
  );
}
