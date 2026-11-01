/* Vitest setup.
 *
 * React 19 refuses to vouch for `act(...)` unless the environment says it is a
 * test environment, and without this every hook test prints a warning that
 * trains people to ignore warnings.
 */
globalThis.IS_REACT_ACT_ENVIRONMENT = true
