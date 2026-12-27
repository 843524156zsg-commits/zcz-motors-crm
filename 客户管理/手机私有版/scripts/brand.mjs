// App icon sizes exported from the official ZCZ Motors Facebook profile photo.
import {readFileSync} from 'node:fs'
export const icons=Object.fromEntries([180,192,512].map(size=>[
  size,readFileSync(new URL(`./brand-${size}.png`,import.meta.url),'base64')
]))
