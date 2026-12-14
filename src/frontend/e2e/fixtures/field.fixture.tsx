import { createRoot } from 'react-dom/client'
import { Field } from '../../src/components/ui'

export function mountField(host: HTMLElement) {
  createRoot(host).render(
    <Field label="Test address" hint="Enter a street and city.">
      <input
        id="named-field"
        aria-invalid="grammar"
        aria-describedby="external-hint external-hint"
        aria-errormessage="external-error"
      />
      <p id="external-hint">External description.</p>
      <p id="external-error">Check the spelling.</p>
    </Field>
  )
}
