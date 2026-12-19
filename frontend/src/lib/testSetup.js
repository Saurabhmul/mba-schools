/* Vitest setup.
 *
 * React 19 refuses to vouch for `act(...)` unless the environment says it is a
 * test environment, and without this every hook test prints a warning that
 * trains people to ignore warnings.
 */
globalThis.IS_REACT_ACT_ENVIRONMENT = true

/* The classic JSX runtime, which is what a test gets.
 *
 * ``@vitejs/plugin-react`` configures the automatic runtime for the *client*
 * consumer only, and Vitest transforms as a server consumer -- so a component
 * imported by a test compiles to ``React.createElement`` however the app
 * itself is built, and throws "React is not defined" the moment it renders.
 * Putting React on the global is the smallest thing that makes a component
 * testable, and it is confined to the test environment: nothing in ``src``
 * may rely on a global React.
 */
import React from 'react'

globalThis.React = React
