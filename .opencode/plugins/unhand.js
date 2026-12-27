// unhand for OpenCode 1 and 2: adds the skill.
import { readFileSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"

const skills = join(dirname(fileURLToPath(import.meta.url)), "..", "..", "skills")

const server = async () => ({
  config: async (config) => {
    config.skills ??= {}
    config.skills.paths ??= []
    if (!config.skills.paths.includes(skills)) config.skills.paths.push(skills)
  },
})

async function setup(ctx) {
  if (!ctx?.skill?.transform) return // OpenCode 1 uses server()
  const path = join(skills, "unhand", "SKILL.md")
  const [, head, content] = readFileSync(path, "utf8").match(/^---\r?\n([\s\S]*?)\r?\n---\r?\n([\s\S]*)$/)
  const description = head.match(/^description: (.*)$/m)[1].trim()
  await ctx.skill.transform((skills) => skills.add({ id: "unhand", name: "unhand", description, path, content }))
}

export default { id: "unhand", server, setup }
