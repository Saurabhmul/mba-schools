/* Six lines, as acharya-ai's is. The provider lives in App.jsx so the shell and
 * the bootstrap stay in one file. */
import { createContext, useContext } from 'react'

import { EMPTY_AUTH } from '../lib/auth.js'

export const AuthContext = createContext(EMPTY_AUTH)
export const useAuth = () => useContext(AuthContext)
