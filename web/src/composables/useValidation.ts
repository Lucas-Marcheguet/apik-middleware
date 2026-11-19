import { reactive } from 'vue'

/** Returns an error message, or undefined when the value is valid. */
export type Validator = () => string | undefined

export type Rules<K extends string> = Partial<Record<K, Validator[]>>

/** Fails on an empty string, null or undefined. */
export const required =
  (value: () => unknown, message: string): Validator =>
  () => {
    const current = value()
    return current === '' || current === null || current === undefined ? message : undefined
  }

/** Fails when a non-empty string does not match (empty values are left to `required`). */
export const pattern =
  (value: () => string, regex: RegExp, message: string): Validator =>
  () => {
    const current = value()
    return current !== '' && !regex.test(current) ? message : undefined
  }

/** Fails when the predicate is false. */
export const check =
  (predicate: () => boolean, message: string): Validator =>
  () =>
    predicate() ? undefined : message

/**
 * Minimal form validation: fields are checked on blur and all at once on submit.
 * `rules` is a getter so that rules may depend on reactive state (e.g. edit mode).
 */
export function useValidation<K extends string>(rules: () => Rules<K>) {
  const errors = reactive<Record<string, string | undefined>>({}) as Partial<Record<K, string>>

  function validateField(field: K): boolean {
    const message = (rules()[field] ?? []).map((validator) => validator()).find(Boolean)
    errors[field] = message
    return !message
  }

  /** Validate every field that has rules; true when all are valid. */
  function validate(): boolean {
    return (Object.keys(rules()) as K[])
      .map(validateField)
      .every(Boolean)
  }

  function clear(): void {
    for (const field of Object.keys(errors) as K[]) delete errors[field]
  }

  return { errors, validate, validateField, clear }
}
