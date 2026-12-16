import test from 'node:test';
import assert from 'node:assert/strict';
import {readRoute, routeUrl} from '../src/navigation.js';

test('refresh restores each sidebar page', () => {
  for (const page of ['dashboard','register','users','departments','reports','devices','settings']) {
    assert.equal(readRoute(routeUrl(page)).page,page);
  }
});
test('department and edit links round trip safely', () => {
  const department='B.Tech - CSE (CYBER SECURITY) & AI';
  const route=readRoute(routeUrl('users',{department,page:2}));
  assert.equal(route.params.get('department'),department);
  assert.equal(route.params.get('page'),'2');
  assert.equal(readRoute(routeUrl('register',{user:'100000001'})).params.get('user'),'100000001');
});
test('unknown routes resolve to overview and empty filters are omitted', () => {
  assert.equal(readRoute('#/invalid').page,'dashboard');
  assert.equal(routeUrl('users',{department:''}),'#/users');
});
