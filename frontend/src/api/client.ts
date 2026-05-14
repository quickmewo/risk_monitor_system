import axios from 'axios'
import { currentCountry } from '../stores/country'

const client = axios.create({
  baseURL: '/api/v1',
  timeout: 10000,
})

// Request interceptor: auto-inject country param when not explicitly provided
client.interceptors.request.use((config) => {
  // Only inject if the caller did NOT already include a 'country' key in params.
  // Uses hasOwnProperty so that explicitly-passed ''/null/ALL/NG all pass through.
  const params = config.params ?? {}
  const hasCountryParam = Object.prototype.hasOwnProperty.call(params, 'country')
  if (!hasCountryParam) {
    config.params = { ...params, country: currentCountry.value }
  }
  return config
})

client.interceptors.response.use(
  (response) => response.data,
  (error) => Promise.reject(error),
)

export default client
