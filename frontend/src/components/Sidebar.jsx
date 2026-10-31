/* The rail. 256px, #0f172a, the single dark surface in the product.
 *
 * `items` is a PROP, never computed here. See lib/nav.js for why.
 */
import { useState } from 'react'
import { NavLink } from 'react-router-dom'

import { Icon } from './Icons.jsx'

const ITEM = 'flex items-center gap-2.5 rounded-lg px-4 py-2.5 text-sm font-medium transition'
const ITEM_IDLE = 'text-slate-300 hover:bg-sidebar-hover hover:text-white'
const ITEM_ACTIVE = 'bg-primary text-white'

function Leaf({ item, onNavigate }) {
  return (
    <NavLink
      to={item.path}
      end={item.end}
      onClick={onNavigate}
      className={({ isActive }) => `${ITEM} ${isActive ? ITEM_ACTIVE : ITEM_IDLE}`}
    >
      {item.icon && <Icon name={item.icon} />}
      <span className="truncate">{item.label}</span>
    </NavLink>
  )
}

function Group({ item, onNavigate }) {
  const [open, setOpen] = useState(item.defaultOpen !== false)
  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className={`${ITEM} w-full ${open ? 'bg-sidebar-hover text-white' : ITEM_IDLE}`}
      >
        {item.icon && <Icon name={item.icon} />}
        <span className="flex-1 truncate text-left">{item.label}</span>
        <Icon name={open ? 'chevronDown' : 'chevron'} className="h-3.5 w-3.5" />
      </button>
      {open && (
        <div className="mt-0.5 space-y-0.5">
          {item.children.map((child) => (
            <NavLink
              key={child.path}
              to={child.path}
              end={child.end}
              onClick={onNavigate}
              className={({ isActive }) =>
                `${ITEM} pl-12 ${isActive ? ITEM_ACTIVE : ITEM_IDLE}`
              }
            >
              <span className="truncate">{child.label}</span>
            </NavLink>
          ))}
        </div>
      )}
    </div>
  )
}

export default function Sidebar({ items, tenantName, user, onSignOut, onNavigate }) {
  return (
    <aside className="fixed inset-y-0 left-0 z-30 hidden w-sidebar flex-col bg-sidebar md:flex">
      <div className="flex items-center gap-3 px-4 py-5">
        <div className="grid h-8 w-8 flex-none place-items-center rounded-lg bg-primary text-sm font-bold text-white">
          T
        </div>
        <div className="min-w-0">
          <div className="text-lg font-bold leading-tight text-white">Teevrix</div>
          <div className="truncate text-xs text-slate-400">{tenantName || 'MBA Lab'}</div>
        </div>
      </div>

      <nav className="flex-1 space-y-1 overflow-y-auto px-2 pb-4">
        {items.map((item) =>
          item.children ? (
            <Group key={item.key} item={item} onNavigate={onNavigate} />
          ) : (
            <Leaf key={item.path} item={item} onNavigate={onNavigate} />
          ),
        )}
      </nav>

      <div className="border-t border-slate-700 px-4 py-4">
        <div className="flex items-center gap-3">
          <div className="grid h-8 w-8 flex-none place-items-center rounded-full bg-slate-600 text-xs font-semibold text-white">
            {(user?.name || '?')
              .split(' ')
              .map((p) => p[0])
              .slice(0, 2)
              .join('')}
          </div>
          <div className="min-w-0 flex-1">
            <div className="truncate text-sm font-medium text-white">{user?.name}</div>
            <div className="truncate text-xs capitalize text-slate-400">
              {(user?.role || '').replace('_', ' ')}
            </div>
          </div>
          <button
            type="button"
            onClick={onSignOut}
            aria-label="Sign out"
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-sidebar-hover hover:text-white"
          >
            <Icon name="signOut" />
          </button>
        </div>
      </div>
    </aside>
  )
}
