// Where the planner's database lives.
// Both values are safe to publish: the database itself decides who can read and write.
// Never put the secret key here.
window.PLANNER_CONFIG = {
  url: '',   // Supabase project address, e.g. https://xxxxxxxx.supabase.co
  key: ''    // Supabase publishable key
};
