import { Navigate, Route, Routes } from 'react-router-dom';
import { AppStateProvider } from '@/store/AppState';
import Dashboard from '@/pages/Dashboard';
import Editor from '@/pages/Editor';
import Timeline from '@/pages/Timeline';
import Voices from '@/pages/Voices';
import Queue from '@/pages/Queue';
import XaiSettingsPage from '@/pages/XaiSettings';
import CharacterProfile from '@/pages/CharacterProfile';
import ImportWizard from '@/pages/ImportWizard';
import MarkupDiff from '@/pages/MarkupDiff';
import AboutFlow from '@/pages/AboutFlow';
import DevAudioPage from '@/audio/DevAudioPage';

export default function App() {
  return (
    <AppStateProvider>
      <Routes>
        <Route path="/" element={<Dashboard />} />
        <Route path="/import" element={<ImportWizard />} />
        <Route path="/voices" element={<Voices />} />
        <Route path="/queue" element={<Queue />} />
        <Route path="/settings" element={<XaiSettingsPage />} />
        <Route path="/about" element={<AboutFlow />} />
        <Route path="/project/:id" element={<Editor />} />
        <Route path="/project/:id/preview" element={<Editor mode="preview" />} />
        <Route path="/project/:id/diff" element={<MarkupDiff />} />
        <Route path="/project/:id/timeline" element={<Timeline />} />
        <Route path="/project/:id/character/:charId" element={<CharacterProfile />} />
        {import.meta.env.VITE_DEV_ROUTES === '1' && <Route path="/dev/audio/:id" element={<DevAudioPage />} />}
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </AppStateProvider>
  );
}
