// Ribbon command handler: opens the task pane.
Office.onReady(() => {
  // ShowTaskpane actions in the manifest handle opening the task pane directly.
});
function openTaskpane(event) {
  if (event) event.completed();
}
if (typeof Office !== 'undefined' && Office.actions) Office.actions.associate('openTaskpane', openTaskpane);
