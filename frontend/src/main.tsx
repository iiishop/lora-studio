import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import './style.css'
import './framing/framing.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)

// Mark keyboard input before the shortcut handler stops propagation at window.
window.addEventListener(
  'keydown',
  () => {
    document.body.dataset.keyboard = 'true'
  },
  true,
)
document.addEventListener(
  'pointerdown',
  () => {
    delete document.body.dataset.keyboard
  },
  true,
)
