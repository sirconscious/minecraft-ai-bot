// Low-level "muscles" of the bot, written in JavaScript because they run every game tick.
// All the decisions (A*, planning, GA...) are made in Python; Python calls these helpers
// through the `javascript` bridge. Data is exchanged as JSON strings (fast and simple).
// vec3 lives in the bridge's node_modules, so Python passes it in with init()
let Vec3 = null
function init (vec3) { Vec3 = vec3.Vec3 }

let stopFlag = false

function stop (bot) {
  stopFlag = true
  bot.clearControlStates()
  try { bot.stopDigging() } catch (e) {}
}

// ---------------------------------------------------------------------------
// World scan -> one character per block (see ai/world.py for the codes)
// index = ((y * sz) + z) * sx + x   (x fastest, then z, then y)
// ---------------------------------------------------------------------------
const HARD = /bedrock|fence|wall|sand|gravel|cactus|magma|campfire|portal|barrier|chest|crafting_table|furnace|bed$|door|trapdoor|_pane|bars|anvil|powder_snow/
function code (block) {
  if (!block) return '2'
  const n = block.name
  if (n === 'water' || n === 'lava' || n === 'bubble_column' || n === 'kelp' || n === 'seagrass' ||
      n === 'tall_seagrass' || (block.getProperties && block.getProperties().waterlogged)) return '3'
  if (block.boundingBox === 'empty') {
    if (n.includes('fire') || n === 'sweet_berry_bush' || n === 'cobweb') return '2'
    return '0'
  }
  if (HARD.test(n)) return '2'
  return '1'
}

function scan (bot, x0, y0, z0, sx, sy, sz) {
  const out = new Array(sx * sy * sz)
  const p = new Vec3(0, 0, 0)
  let i = 0
  for (let y = 0; y < sy; y++) {
    for (let z = 0; z < sz; z++) {
      for (let x = 0; x < sx; x++) {
        p.x = x0 + x; p.y = y0 + y; p.z = z0 + z
        out[i++] = code(bot.blockAt(p, false))
      }
    }
  }
  return out.join('')
}

// ---------------------------------------------------------------------------
// Digging with the best tool in the inventory
// ---------------------------------------------------------------------------
async function equipFor (bot, block) {
  let best = null
  let bestT = block.digTime(null, false, false, false, [], bot.entity.effects)
  for (const it of bot.inventory.items()) {
    const t = block.digTime(it.type, false, false, false, [], bot.entity.effects)
    if (t < bestT) { bestT = t; best = it }
  }
  if (best) await bot.equip(best, 'hand')
}

async function digAt (bot, x, y, z) {
  const block = bot.blockAt(new Vec3(x, y, z))
  if (!block || block.boundingBox === 'empty') return true
  if (!bot.canDigBlock(block)) return false
  await equipFor(bot, block)
  await bot.lookAt(block.position.offset(0.5, 0.5, 0.5), true)
  await bot.dig(block, true)
  return true
}

async function digBlock (bot, x, y, z) {
  try {
    const ok = await digAt(bot, x, y, z)
    return JSON.stringify({ ok })
  } catch (e) { return JSON.stringify({ ok: false, reason: String(e.message || e) }) }
}

// ---------------------------------------------------------------------------
// Path following: walk from waypoint to waypoint, digging what A* asked to dig.
// steps = [[x, y, z, [[dx, dy, dz], ...]], ...]
// ---------------------------------------------------------------------------
async function followPath (bot, stepsJson) {
  const steps = JSON.parse(stepsJson)
  stopFlag = false
  try {
    for (let i = 1; i < steps.length; i++) {
      const [x, y, z, dig] = steps[i]
      for (const d of dig || []) {
        for (let k = 0; k < 4; k++) {                 // falling sand etc: dig until clear
          const b = bot.blockAt(new Vec3(d[0], d[1], d[2]))
          if (!b || b.boundingBox === 'empty') break
          bot.clearControlStates()
          await digAt(bot, d[0], d[1], d[2])
        }
        if (stopFlag) return JSON.stringify({ ok: false, index: i, reason: 'stopped' })
      }
      const target = new Vec3(x + 0.5, y, z + 0.5)
      const last = i === steps.length - 1
      const t0 = Date.now()
      while (true) {
        if (stopFlag) { bot.clearControlStates(); return JSON.stringify({ ok: false, index: i, reason: 'stopped' }) }
        const pos = bot.entity.position
        const dx = target.x - pos.x
        const dz = target.z - pos.z
        const close = Math.hypot(dx, dz) < (last ? 0.25 : 0.35)
        if (close && Math.abs(pos.y - y) < 0.6) break
        if (Date.now() - t0 > 4000) {
          bot.clearControlStates()
          return JSON.stringify({ ok: false, index: i, reason: 'stuck' })
        }
        await bot.look(Math.atan2(-dx, -dz), 0, true)
        bot.setControlState('forward', !close)
        bot.setControlState('jump', y > pos.y + 0.5 && bot.entity.onGround)
        await bot.waitForTicks(1)
      }
    }
    bot.clearControlStates()
    await bot.waitForTicks(2)
    return JSON.stringify({ ok: true, index: steps.length - 1 })
  } catch (e) {
    bot.clearControlStates()
    return JSON.stringify({ ok: false, index: -1, reason: String(e.message || e) })
  }
}

// ---------------------------------------------------------------------------
// Perception
// ---------------------------------------------------------------------------
function inventory (bot) {
  const inv = {}
  for (const it of bot.inventory.items()) inv[it.name] = (inv[it.name] || 0) + it.count
  return JSON.stringify(inv)
}

function findBlocks (bot, namesJson, maxDistance, count) {
  const ids = JSON.parse(namesJson)
    .map(n => bot.registry.blocksByName[n]).filter(Boolean).map(b => b.id)
  const found = bot.findBlocks({ matching: ids, maxDistance, count })
  return JSON.stringify(found.map(p => [p.x, p.y, p.z]))
}

function nearestHostile (bot, radius) {
  let best = null
  for (const id in bot.entities) {
    const e = bot.entities[id]
    if (e === bot.entity || !e.position) continue
    const hostile = e.type === 'hostile' || e.kind === 'Hostile mobs'
    if (!hostile) continue
    const d = e.position.distanceTo(bot.entity.position)
    if (d <= radius && (!best || d < best.d)) best = { e, d }
  }
  return best
}

function facts (bot) {
  const h = nearestHostile(bot, 16)
  const foods = bot.registry.foodsByName || {}
  const hasFood = bot.inventory.items().some(it => foods[it.name])
  const p = bot.entity.position
  return JSON.stringify({
    time: bot.time.timeOfDay,
    health: bot.health,
    food: bot.food,
    has_food: hasFood,
    hostile_dist: h ? h.d : null,
    hostile_name: h ? h.e.name : null,
    pos: [Math.floor(p.x), Math.floor(p.y), Math.floor(p.z)]
  })
}

function nearestDrop (bot, radius) {
  let best = null
  for (const id in bot.entities) {
    const e = bot.entities[id]
    if (e.name !== 'item' || !e.position) continue
    const d = e.position.distanceTo(bot.entity.position)
    if (d <= radius && (!best || d < best.d)) best = { d, p: e.position }
  }
  return JSON.stringify(best ? [Math.floor(best.p.x), Math.floor(best.p.y), Math.floor(best.p.z)] : null)
}

// ---------------------------------------------------------------------------
// Crafting
// ---------------------------------------------------------------------------
function nearestTable (bot, maxDistance) {
  const t = bot.findBlock({ matching: bot.registry.blocksByName.crafting_table.id, maxDistance })
  return JSON.stringify(t ? [t.position.x, t.position.y, t.position.z] : null)
}

async function craft (bot, name, times) {
  // One craft at a time with a short pause: crafting several in a row too fast can make
  // the server's slot updates arrive late (mineflayer then times out on "updateSlot:0").
  const item = bot.registry.itemsByName[name]
  if (!item) return JSON.stringify({ ok: false, reason: 'unknown item ' + name })
  let done = 0
  let lastErr = ''
  for (let attempt = 0; done < times && attempt < times + 3; attempt++) {
    try {
      const table = bot.findBlock({ matching: bot.registry.blocksByName.crafting_table.id, maxDistance: 5 })
      const recipes = bot.recipesFor(item.id, null, 1, table)
      if (!recipes.length) { lastErr = 'no recipe / missing ingredients for ' + name; break }
      await bot.craft(recipes[0], 1, table)
      done++
      await bot.waitForTicks(6)
    } catch (e) {
      lastErr = String(e.message || e)
      try { if (bot.currentWindow) bot.closeWindow(bot.currentWindow) } catch (e2) {}
      await bot.waitForTicks(20)
    }
  }
  return JSON.stringify(done >= times ? { ok: true } : { ok: false, reason: `crafted ${done}/${times}: ${lastErr}` })
}

async function placeTable (bot) {
  try {
    const item = bot.inventory.items().find(it => it.name === 'crafting_table')
    if (!item) return JSON.stringify({ ok: false, reason: 'no crafting_table in inventory' })
    const me = bot.entity.position.floored()
    const spots = []
    for (const [dx, dz] of [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [-1, -1], [1, -1], [-1, 1], [2, 0], [0, 2], [-2, 0], [0, -2]]) {
      for (const dy of [0, 1, -1]) spots.push(me.offset(dx, dy, dz))
    }
    for (const p of spots) {
      const here = bot.blockAt(p)
      const below = bot.blockAt(p.offset(0, -1, 0))
      if (here && here.name === 'air' && below && below.boundingBox === 'block') {
        await bot.equip(item, 'hand')
        await bot.lookAt(below.position.offset(0.5, 1, 0.5), true)
        await bot.placeBlock(below, new Vec3(0, 1, 0))
        return JSON.stringify({ ok: true, pos: [p.x, p.y, p.z] })
      }
    }
    return JSON.stringify({ ok: false, reason: 'no free spot to place the table' })
  } catch (e) { return JSON.stringify({ ok: false, reason: String(e.message || e) }) }
}

// ---------------------------------------------------------------------------
// Reactive actions (decided by forward chaining in Python)
// ---------------------------------------------------------------------------
async function eat (bot) {
  try {
    const foods = bot.registry.foodsByName || {}
    const food = bot.inventory.items().find(it => foods[it.name])
    if (!food) return 'no food'
    await bot.equip(food, 'hand')
    await bot.consume()
    return 'ate ' + food.name
  } catch (e) { return 'eat failed: ' + (e.message || e) }
}

async function attack (bot) {
  const h = nearestHostile(bot, 6)
  if (!h) return 'nothing to attack'
  const weapons = ['netherite_sword', 'diamond_sword', 'iron_sword', 'stone_sword', 'wooden_sword',
    'stone_axe', 'wooden_axe']
  const w = bot.inventory.items().find(it => weapons.includes(it.name))
  if (w) await bot.equip(w, 'hand')
  await bot.lookAt(h.e.position.offset(0, h.e.height * 0.8, 0), true)
  bot.attack(h.e)
  return 'attacked ' + h.e.name
}

async function flee (bot) {
  const h = nearestHostile(bot, 16)
  if (!h) return 'nothing to flee'
  const p = bot.entity.position
  const yaw = Math.atan2(-(p.x - h.e.position.x), -(p.z - h.e.position.z))
  await bot.look(yaw, 0, true)
  bot.setControlState('forward', true)
  bot.setControlState('sprint', true)
  bot.setControlState('jump', true)
  await bot.waitForTicks(30)
  bot.clearControlStates()
  return 'fled from ' + h.e.name
}

module.exports = {
  init, scan, followPath, digBlock, inventory, findBlocks, facts, nearestDrop,
  nearestTable, craft, placeTable, eat, attack, flee, stop
}
