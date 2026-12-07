import { createRoot } from 'react-dom/client';
import App from './App';
import { AppearanceProvider, initializeAppearance } from './appearance';
import './themes.css';
import './styles.css';

const initial = initializeAppearance();
createRoot(document.getElementById('root')!).render(
  <AppearanceProvider initial={initial}><App /></AppearanceProvider>,
);
